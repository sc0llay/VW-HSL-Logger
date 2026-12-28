import os
import time

import pytest

import app

CONFIGS = os.path.join(os.path.dirname(__file__), "..", "configs")
S50 = "parameters_3e_S50.csv"


@pytest.fixture
def api(tmp_path):
    api = app.Api(CONFIGS, str(tmp_path))
    yield api
    api.disconnect()


def test_only_the_six_functions_are_exposed(api):
    names = [f.__name__ for f in api.exposed_functions()]
    assert names == [
        "list_param_configs",
        "connect",
        "disconnect",
        "start_logging",
        "stop_logging",
        "get_status",
    ]


def test_simulated_session(api):
    result = api.connect("Simulated", None, S50)
    assert result["ok"] and any(c["unit"] == "°C" for c in result["channels"])
    assert api.start_logging("20") == {"ok": True}
    assert api.get_status()["logging"]
    assert api.stop_logging() == {"ok": True}
    assert api.disconnect() == {"ok": True}
    assert api.start_logging(20) == {"ok": False, "error": "Not connected"}


@pytest.mark.parametrize(
    "name", ["../configs/" + S50, os.path.abspath(os.path.join(CONFIGS, S50)), "missing.csv"]
)
def test_only_listed_configs_can_be_opened(api, name):
    assert not api.connect("Simulated", None, name)["ok"]


def test_connecting_again_stops_the_first_engine(api):
    api.connect("Simulated", None, S50)
    api.start_logging(20)
    first = api.engine
    assert api.connect("Simulated", None, S50)["ok"]
    assert first._poll_thread is None and first.conn is None


def test_negative_fps_uses_the_default(api):
    api.connect("Simulated", None, S50)
    api.start_logging(-5)
    assert api.engine._fps == app.DEFAULT_FPS


def test_lost_connection_is_reported_and_recovers(api):
    api.connect("Simulated", None, S50)
    api.start_logging(50)
    engine = api.engine
    real_poll = engine._poll_once
    engine._poll_once = lambda: None  # unplugged: no valid replies
    time.sleep(0.1)
    rows = api.get_status()["rows"]
    api.last_sample_time -= app.NO_DATA_AFTER
    assert not api.get_status()["receiving"]
    time.sleep(0.1)
    assert api.get_status()["rows"] == rows
    engine._poll_once = real_poll
    time.sleep(0.2)
    assert api.get_status()["receiving"]
