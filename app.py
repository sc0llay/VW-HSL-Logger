"""
VW HSL Logger — pywebview entry point.

Bridges the ui/ frontend to backend.logger_engine.LoggerEngine (real ECU)
or backend.simulated_engine.SimulatedEngine (no hardware required), and
pushes live samples into the page via window.evaluate_js on a fixed-rate
timer, decoupled from the ECU poll rate.
"""

import json
import logging
import logging.handlers
import os
import queue
import shutil
import sys
import tempfile
import threading
import time

import webview

from backend.logger_engine import LoggerEngine, list_available_configs
from backend.simulated_engine import SimulatedEngine

__version__ = "1.1.0"

UI_PUSH_HZ = 30
DEFAULT_FPS = 20
NO_DATA_AFTER = 3  # seconds without a sample before the UI says so

logger = logging.getLogger("App")


def _bundle_dir():
    # Read-only resources (ui/, default configs). Under PyInstaller --onefile
    # this is the temp extraction dir (sys._MEIPASS); otherwise the source tree.
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def _is_writable(path):
    try:
        with tempfile.TemporaryFile(dir=path):
            return True
    except OSError:
        return False


def _app_dir():
    # Writable location for logs/, configs/, app.log. Next to the .exe when
    # frozen, so a --onefile build stays "portable" (one exe + one folder
    # next to it) instead of scattering state into a temp dir that gets
    # wiped on exit. Only a read-only folder (e.g. Program Files) falls back
    # to the user's local app data.
    if not getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(__file__))
    exe_dir = os.path.dirname(sys.executable)
    if _is_writable(exe_dir):
        return exe_dir
    fallback = os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "VW-HSL-Logger"
    )
    os.makedirs(fallback, exist_ok=True)
    return fallback


BUNDLE_DIR = _bundle_dir()
APP_DIR = _app_dir()
CONFIGS_DIR = os.path.join(APP_DIR, "configs")
LOGS_DIR = os.path.join(APP_DIR, "logs")
UI_INDEX = os.path.join(BUNDLE_DIR, "ui", "index.html")


def _setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        handlers=[
            logging.handlers.RotatingFileHandler(
                os.path.join(APP_DIR, "app.log"),
                maxBytes=5_000_000,
                backupCount=2,
                encoding="utf-8",
            )
        ],
    )


def _ensure_configs_dir():
    # Packaged build: put the shipped parameter CSVs in the writable configs/
    # folder next to the exe, where users can edit them and add their own.
    # Only missing files are copied, so an update brings its new ones without
    # touching any that are already there.
    os.makedirs(CONFIGS_DIR, exist_ok=True)
    bundled_defaults = os.path.join(BUNDLE_DIR, "configs")
    if not os.path.isdir(bundled_defaults):
        return
    for name in os.listdir(bundled_defaults):
        if name.endswith(".csv") and not os.path.exists(os.path.join(CONFIGS_DIR, name)):
            shutil.copy(os.path.join(bundled_defaults, name), os.path.join(CONFIGS_DIR, name))


class Api:
    """What the page can ask for. pywebview runs every call on its own thread,
    so anything that changes the engine takes the lock."""

    def __init__(self, configs_dir=CONFIGS_DIR, logs_dir=LOGS_DIR):
        self.configs_dir = configs_dir
        self.logs_dir = logs_dir
        self.engine = None
        self.sample_queue = queue.Queue()
        self.row_count = 0
        self.log_start_time = None
        self.last_sample_time = 0
        self._logging = False
        self._lock = threading.RLock()

    def exposed_functions(self):
        """Plain functions for window.expose().

        Passing this object as js_api would let page scripts reach every
        attribute behind it (e.g. engine.conn.send), not just these six.
        """

        def list_param_configs():
            return self.list_param_configs()

        def connect(interface, interface_path, config_file):
            return self.connect(interface, interface_path, config_file)

        def disconnect():
            return self.disconnect()

        def start_logging(fps):
            return self.start_logging(fps)

        def stop_logging():
            return self.stop_logging()

        def get_status():
            return self.get_status()

        return (
            list_param_configs,
            connect,
            disconnect,
            start_logging,
            stop_logging,
            get_status,
        )

    # ---- setup ----

    def list_param_configs(self):
        return list_available_configs(self.configs_dir)

    def connect(self, interface, interface_path, config_file):
        with self._lock:
            try:
                if config_file not in self.list_param_configs():
                    raise ValueError("Parameter config not found: %s" % config_file)
                self.disconnect()

                if interface == "Simulated":
                    engine = SimulatedEngine(log_dir=self.logs_dir)
                else:
                    engine = LoggerEngine(log_dir=self.logs_dir)

                params = engine.load_param_csv(os.path.join(self.configs_dir, config_file))
                engine.connect(interface, interface_path=interface_path)

                self.engine = engine
                channels = [
                    {
                        "name": p["name"],
                        "unit": p["unit"],
                        "progMin": p["prog_min"],
                        "progMax": p["prog_max"],
                        "warnMin": p["warn_min"],
                        "warnMax": p["warn_max"],
                    }
                    for p in params
                ]
                return {"ok": True, "channels": channels}
            except Exception as exc:
                logger.exception("connect() failed")
                return {"ok": False, "error": str(exc)}

    def disconnect(self):
        with self._lock:
            if self.engine is not None:
                try:
                    self.engine.disconnect()
                except Exception:
                    logger.exception("disconnect() raised")
                self.engine = None
            self._logging = False
            return {"ok": True}

    # ---- logging ----

    def start_logging(self, fps):
        with self._lock:
            if self.engine is None:
                return {"ok": False, "error": "Not connected"}
            try:
                fps = int(fps)
                self.row_count = 0
                self.sample_queue = queue.Queue()
                self.engine.start(
                    fps=fps if fps > 0 else DEFAULT_FPS,
                    sample_callback=self._on_sample,
                    csv_enabled=True,
                )
                self._logging = True
                self.log_start_time = time.time()
                self.last_sample_time = time.monotonic()
                return {"ok": True}
            except Exception as exc:
                logger.exception("start_logging() failed")
                return {"ok": False, "error": str(exc)}

    def stop_logging(self):
        with self._lock:
            if self.engine is not None:
                self.engine.stop()
            self._logging = False
            return {"ok": True}

    def get_status(self):
        engine = self.engine
        running = self._logging and self.log_start_time
        elapsed = (time.time() - self.log_start_time) if running else 0
        return {
            "connected": engine is not None,
            "logging": self._logging,
            "elapsed": elapsed,
            "rows": self.row_count,
            "receiving": time.monotonic() - self.last_sample_time < NO_DATA_AFTER,
            "error": engine.last_error if engine is not None else None,
        }

    def _on_sample(self, sample):
        self.last_sample_time = time.monotonic()
        self.sample_queue.put(sample)
        self.row_count += 1


def push_loop(window, api_obj):
    delay = 1.0 / UI_PUSH_HZ
    while not window.events.closed.is_set():
        time.sleep(delay)
        batch = []
        try:
            while True:
                batch.append(api_obj.sample_queue.get_nowait())
        except queue.Empty:
            pass
        if batch:
            try:
                window.evaluate_js("window.onSamples(%s)" % json.dumps(batch))
            except Exception:
                logger.exception("evaluate_js push failed")


def _webview2_missing():
    """True if pywebview fell back to Internet Explorer, which cannot run the UI."""
    return sys.platform == "win32" and webview.renderer != "edgechromium"


def _show_error(message):
    logger.error(message)
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "VW HSL Logger", 0x10)


def main():
    _setup_logging()
    logger.info("VW HSL Logger %s", __version__)
    _ensure_configs_dir()
    smoke_test = "--smoke-test" in sys.argv
    if smoke_test:
        logging.getLogger("pywebview").setLevel(logging.DEBUG)
    exit_code = 0

    api_obj = Api()
    window = webview.create_window(
        "VW HSL Logger",
        UI_INDEX,
        width=1280,
        height=860,
        min_size=(1000, 700),
        background_color="#0a0d12",
    )
    window.expose(*api_obj.exposed_functions())

    started = threading.Event()

    def on_loaded():
        if started.is_set():
            return
        started.set()
        threading.Thread(target=push_loop, args=(window, api_obj), daemon=True).start()

    def on_started():
        nonlocal exit_code
        if smoke_test:
            from smoke_test import run

            exit_code = run(window, api_obj, webview.renderer, APP_DIR)
            window.destroy()
        elif _webview2_missing():
            _show_error(
                "The Microsoft Edge WebView2 Runtime is needed but was not found.\n\n"
                "Install the Evergreen Runtime from Microsoft, then start the app again."
            )
            window.destroy()

    window.events.loaded += on_loaded
    webview.start(on_started, debug="--debug" in sys.argv)
    api_obj.disconnect()  # release the interface when the window is closed
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
