import json
import os
import struct
import threading
import time

import pytest
from fakes import ScriptedConnection, make_reply

from backend.logger_engine import LoggerEngine, list_available_configs
from backend.simulated_engine import SimulatedEngine

HERE = os.path.dirname(__file__)
CONFIGS = os.path.join(HERE, "..", "configs")
S50 = os.path.join(CONFIGS, "parameters_3e_S50.csv")
HEADER = "Name,Unit,Equation,Address,Length,Signed,ProgMin,ProgMax,Enabled,Assign To\n"

with open(os.path.join(HERE, "golden", "protocol.json"), encoding="utf-8") as f:
    GOLDEN = json.load(f)


def wait_until(check, timeout=5):
    deadline = time.time() + timeout
    while not check():
        assert time.time() < deadline, "timed out"
        time.sleep(0.01)


def engine_with(tmp_path, replies, config=S50):
    engine = LoggerEngine(str(tmp_path / "logs"))
    engine.load_param_csv(str(config))
    engine.conn = ScriptedConnection(replies)
    return engine


def write_config(tmp_path, *rows, encoding="utf-8"):
    path = tmp_path / "custom.csv"
    path.write_text(HEADER + "\n".join(rows) + "\n", encoding=encoding)
    return path


@pytest.mark.parametrize("case", sorted(GOLDEN))
def test_same_requests_and_log_as_before_modernisation(tmp_path, case):
    """Bytes sent and rows logged, recorded from the original code."""
    config, mode = case.split(":")
    engine = LoggerEngine(str(tmp_path))
    params = engine.load_param_csv(os.path.join(CONFIGS, config))
    replies = [b"\x7e\x00"] + [make_reply(params, i) for i in range(8)]
    conn = engine.conn = ScriptedConnection(replies)
    samples = []
    engine.start(mode=mode, fps=0, sample_callback=samples.append)
    wait_until(lambda: len(samples) == 8)
    engine.stop()

    assert [d.hex() for d in conn.sent[:2]] == GOLDEN[case]["sent"]
    assert len(set(conn.sent[1:])) == 1
    with open(engine._csv_path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    assert lines[:2] + [line.split(",", 1)[1] for line in lines[2:]] == GOLDEN[case]["csv"]


@pytest.mark.parametrize("reply", [None, b"", b"\x7e", b"\x7f\x3e\x31"])
def test_bad_replies_are_not_logged_as_data(tmp_path, reply):
    engine = engine_with(tmp_path, [reply])
    assert engine._poll_once() is None


def test_late_reply_is_not_used_for_the_next_request(tmp_path):
    engine = engine_with(tmp_path, [None, b"\x7e\x01"])
    engine._send_raw(b"\x01")
    engine.conn.rxqueue.put(b"late")
    engine._send_raw(b"\x02")
    assert engine.conn.rxqueue.empty()
    engine.conn.rxqueue.put(b"not late")
    engine._send_raw(b"\x03")
    assert engine.conn.rxqueue.qsize() == 1


def test_rejected_setup_raises(tmp_path):
    engine = engine_with(tmp_path, [b"\x7f\x3e\x12"])
    with pytest.raises(RuntimeError, match="ECU rejected"):
        engine.start()


@pytest.mark.parametrize("address", ["0x0c", "0x2032"])
def test_unreadable_or_mixed_addresses_never_reach_the_ecu(tmp_path, address):
    config = write_config(
        tmp_path, "A,V,x,0xd0001234,1,FALSE,0,1,TRUE,", "B,V,x,%s,1,FALSE,0,1,TRUE," % address
    )
    engine = engine_with(tmp_path, [], config)
    with pytest.raises(ValueError, match="B: address"):
        engine.start()
    assert engine.conn.sent == []


@pytest.mark.parametrize("name", list_available_configs(CONFIGS))
def test_every_shipped_config_loads_in_its_own_mode(name):
    engine = LoggerEngine()
    params = engine.load_param_csv(os.path.join(CONFIGS, name))
    assert engine.config_mode() == ("22" if "_22" in name else "HSL")
    assert len({p["name"] for p in params}) == len(params)


def test_negative_signed_float(tmp_path):
    config = write_config(tmp_path, "A,V,x,0xd0001234,4,TRUE,0,1,TRUE,")
    engine = engine_with(tmp_path, [b"\x7e" + struct.pack("<f", -1.5)], config)
    assert engine._poll_once()["A"] == -1.5


def test_restart_waits_for_the_previous_run(tmp_path):
    engine = engine_with(tmp_path, [])
    release = threading.Event()
    calls = []

    def wait_frame(timeout=4):
        calls.append(threading.current_thread())
        if len(calls) == 1:
            return b"\x7e\x00"
        if len(calls) == 2:
            release.wait(10)
            return None
        return b"\x7e\x00" if len(calls) == 3 else make_reply(engine.params, 1)

    engine.conn.wait_frame = wait_frame
    engine.start()
    wait_until(lambda: len(calls) == 2)
    old_thread = engine._poll_thread
    engine.stop()  # gives up waiting after 2 s
    assert old_thread.is_alive()
    threading.Timer(0.5, release.set).start()
    engine.start()
    assert not old_thread.is_alive()
    engine.stop()


def test_write_error_ends_the_run_and_is_reported(tmp_path):
    engine = SimulatedEngine(str(tmp_path))
    engine.load_param_csv(S50)
    engine.connect()

    def full(_sample):
        raise OSError("No space left on device")

    engine._write_csv_row = full
    engine.start(fps=50)
    wait_until(lambda: engine.last_error)
    assert "No space left" in engine.last_error
    engine.stop()


def test_failed_open_leaves_engine_disconnected(monkeypatch):
    class Broken(ScriptedConnection):
        def open(self):
            raise OSError("port busy")

    conn = Broken([])
    monkeypatch.setattr("backend.logger_engine.connection_setup", lambda *a, **k: conn)
    engine = LoggerEngine()
    with pytest.raises(OSError):
        engine.connect("USBISOTP", "COM5")
    assert conn.closed and engine.conn is None


def test_usb_needs_a_port():
    with pytest.raises(ValueError, match="serial port"):
        LoggerEngine().connect("USBISOTP")


@pytest.mark.parametrize(
    "encoding,stored", [("utf-8", "utf-8"), ("utf-8-sig", "utf-8"), ("cp1252", "cp1252")]
)
def test_config_encodings(tmp_path, encoding, stored):
    config = write_config(tmp_path, "T °,°C,x,0xd0001234,1,FALSE,nan,1,TRUE,", encoding=encoding)
    engine = engine_with(tmp_path, [], config)
    assert engine.params[0]["name"] == "T °" and engine.params[0]["unit"] == "°C"
    assert engine.params[0]["prog_min"] == 0.0
    engine._open_csv("Logging_")
    engine._close_csv()
    with open(engine._csv_path, encoding=stored) as f:
        assert f.readline() == "Time,T °\n"


def test_bad_row_names_the_line(tmp_path):
    config = write_config(tmp_path, "A,V,x,0xd0001234,one,TRUE,0,1,TRUE,")
    with pytest.raises(ValueError, match="custom.csv, line 2"):
        LoggerEngine().load_param_csv(str(config))


def test_configs_listed_from_folder_with_brackets(tmp_path):
    folder = tmp_path / "Logger[1]"
    folder.mkdir()
    (folder / "b.csv").touch()
    (folder / "a.csv").touch()
    assert list_available_configs(str(folder)) == ["a.csv", "b.csv"]


def test_simulated_run(tmp_path):
    engine = SimulatedEngine(str(tmp_path))
    params = engine.load_param_csv(S50)
    engine.connect()
    samples = []
    engine.start(fps=50, sample_callback=samples.append)
    wait_until(lambda: len(samples) > 30)
    engine.stop()
    engine.disconnect()
    assert set(samples[-1]) == {"time"} | {p["name"] for p in params}
    assert any(s["Boost"] for s in samples[5:]) and any(s["Calc TQ"] for s in samples[5:])
    assert all(0 <= s["Engine Speed"] <= 7000 for s in samples)
    with open(engine._csv_path, encoding="utf-8") as f:
        assert len(f.readlines()) == len(samples) + 2
