"""
Drives the real window through a short Simulated log. Run by CI on the built
exe with --smoke-test. Writes smoke-test.json beside the exe and returns the
process exit code.
"""

import importlib
import json
import os
import struct
import sys
import time


def _wait_for(check, what, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if check():
            return
        time.sleep(0.2)
    raise RuntimeError("Timed out waiting for " + what)


def run(window, api, renderer, app_dir):
    result = {"renderer": renderer, "bits": struct.calcsize("P") * 8, "ok": False}
    try:

        def js(code):
            return window.evaluate_js(code)

        # The first WebView2 start on a clean machine can take a while
        started = time.time()
        loaded = window.events.loaded.wait(90)
        result["load_seconds"] = round(time.time() - started, 1)
        assert loaded, "the page did not load"

        if sys.platform == "win32":
            assert renderer == "edgechromium", "WebView2 is not in use"
            importlib.import_module("backend.connections.j2534_connection")
        importlib.import_module("backend.connections.usb_isotp_connection")

        _wait_for(
            lambda: js("document.querySelectorAll('#configSelect option').length") or 0,
            "the config list",
        )
        js(
            "document.getElementById('configSelect').value = 'parameters_3e_S50.csv';"
            "document.getElementById('connectBtn').click()"
        )
        _wait_for(lambda: js("!document.getElementById('startStopBtn').disabled"), "connect")
        js("document.getElementById('startStopBtn').click()")
        _wait_for(lambda: api.row_count > 40, "samples")
        result["tiles"] = js("document.querySelectorAll('.tile').length")
        result["live_tiles"] = js(
            "[...document.querySelectorAll('.tile .v')]"
            ".filter(e => !e.textContent.startsWith('--')).length"
        )
        result["units"] = js(
            "[...new Set([...document.querySelectorAll('.tile .v span')]"
            ".map(e => e.textContent))].join(' ')"
        )
        js("document.getElementById('startStopBtn').click()")
        _wait_for(lambda: not api.get_status()["logging"], "stop")
        result["rows"] = api.row_count

        assert result["tiles"] > 0 and result["live_tiles"] == result["tiles"], "tiles not live"
        assert "\u00c2" not in result["units"], "units decoded with the wrong encoding"
        logs = os.path.join(app_dir, "logs")
        with open(os.path.join(logs, max(os.listdir(logs))), encoding="utf-8") as f:
            assert len(f.readlines()) == result["rows"] + 2, "CSV rows do not match"
        result["ok"] = True
    except Exception as exc:
        result["error"] = "%s: %s" % (type(exc).__name__, exc)
    with open(os.path.join(app_dir, "smoke-test.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    return 0 if result["ok"] else 1
