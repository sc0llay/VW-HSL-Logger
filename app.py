"""
VW HSL Logger — pywebview entry point.

Bridges the ui/ frontend to backend.logger_engine.LoggerEngine (real ECU)
or backend.simulated_engine.SimulatedEngine (no hardware required), and
pushes live samples into the page via window.evaluate_js on a fixed-rate
timer, decoupled from the ECU poll rate.
"""

import json
import logging
import os
import queue
import sys
import threading
import time

import webview

from backend.logger_engine import LoggerEngine, list_available_configs
from backend.simulated_engine import SimulatedEngine

def _bundle_dir():
    # Read-only resources (ui/, default configs). Under PyInstaller --onefile
    # this is the temp extraction dir (sys._MEIPASS); otherwise the source tree.
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def _app_dir():
    # Writable location for logs/, configs/, app.log. Next to the .exe when
    # frozen, so a --onefile build stays "portable" (one exe + one folder
    # next to it) instead of scattering state into a temp dir that gets
    # wiped on exit or an AppData path the user can't find.
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


BUNDLE_DIR = _bundle_dir()
APP_DIR = _app_dir()
CONFIGS_DIR = os.path.join(APP_DIR, "configs")
LOGS_DIR = os.path.join(APP_DIR, "logs")
UI_INDEX = os.path.join(BUNDLE_DIR, "ui", "index.html")

UI_PUSH_HZ = 30

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(os.path.join(APP_DIR, "app.log"))],
)
logger = logging.getLogger("App")


def _ensure_configs_dir():
    # First run of a packaged build: seed the writable configs/ folder next
    # to the exe from the bundled defaults, so users can see the shipped
    # parameter CSVs immediately and drop their own alongside them.
    os.makedirs(CONFIGS_DIR, exist_ok=True)
    if os.listdir(CONFIGS_DIR):
        return
    bundled_defaults = os.path.join(BUNDLE_DIR, "configs")
    if not os.path.isdir(bundled_defaults):
        return
    import shutil
    for name in os.listdir(bundled_defaults):
        if name.endswith(".csv"):
            shutil.copy(os.path.join(bundled_defaults, name), os.path.join(CONFIGS_DIR, name))


class Api:
    def __init__(self):
        self.engine = None
        self.sample_queue = queue.Queue()
        self.row_count = 0
        self.log_start_time = None
        self._logging = False

    # ---- setup ----

    def list_param_configs(self):
        return list_available_configs(CONFIGS_DIR)

    def connect(self, interface, interface_path, config_file):
        try:
            if interface == "Simulated":
                engine = SimulatedEngine(log_dir=LOGS_DIR)
            else:
                engine = LoggerEngine(log_dir=LOGS_DIR)

            params = engine.load_param_csv(os.path.join(CONFIGS_DIR, config_file))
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
            self.engine = None
            return {"ok": False, "error": str(exc)}

    def disconnect(self):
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
        if self.engine is None:
            return {"ok": False, "error": "Not connected"}
        try:
            self.row_count = 0
            self.sample_queue = queue.Queue()
            self.engine.start(
                mode="HSL",
                fps=int(fps),
                sample_callback=self._on_sample,
                csv_enabled=True,
            )
            self._logging = True
            self.log_start_time = time.time()
            return {"ok": True}
        except Exception as exc:
            logger.exception("start_logging() failed")
            return {"ok": False, "error": str(exc)}

    def stop_logging(self):
        if self.engine is not None:
            self.engine.stop()
        self._logging = False
        return {"ok": True}

    def get_status(self):
        elapsed = (time.time() - self.log_start_time) if (self._logging and self.log_start_time) else 0
        return {"connected": self.engine is not None, "logging": self._logging,
                "elapsed": elapsed, "rows": self.row_count}

    def _on_sample(self, sample):
        self.sample_queue.put(sample)
        self.row_count += 1


def push_loop(window, api_obj):
    delay = 1.0 / UI_PUSH_HZ
    while True:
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


def main():
    _ensure_configs_dir()
    api_obj = Api()
    window = webview.create_window(
        "VW HSL Logger",
        UI_INDEX,
        js_api=api_obj,
        width=1280,
        height=860,
        min_size=(1000, 700),
        background_color="#0a0d12",
    )

    def on_loaded():
        t = threading.Thread(target=push_loop, args=(window, api_obj), daemon=True)
        t.start()

    window.events.loaded += on_loaded
    webview.start(debug="--debug" in sys.argv)


if __name__ == "__main__":
    main()
