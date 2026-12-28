"""Mode 22 (standard UDS reads), which stock and patched ECUs both support."""

import os
import random
import time

import pytest
from fakes import FakeEcu22
from test_engine import wait_until, write_config

import app
from backend.logger_engine import LoggerEngine

CONFIG = os.path.join(os.path.dirname(__file__), "..", "configs", "parameters_22.csv")


def ecu_values(params, seed=1):
    rng = random.Random(seed)
    return {
        p["address"]: bytes(rng.randrange(256) for _ in range(p["length"]))
        for p in params
        if not p["virtual"]
    }


def engine_for(tmp_path, config=CONFIG, drop=(), **ecu_options):
    engine = LoggerEngine(str(tmp_path / "logs"))
    params = engine.load_param_csv(str(config))
    values = {k: v for k, v in ecu_values(params).items() if k not in drop}
    engine.conn = FakeEcu22(values, **ecu_options)
    return engine


def run(engine, count=4):
    samples = []
    engine.start(fps=0, sample_callback=samples.append)
    wait_until(lambda: len(samples) >= count)
    engine.stop()
    return samples


def test_requests_and_values(tmp_path):
    engine = engine_for(tmp_path)
    engine.conn.values.update(
        {"f40c": bytes.fromhex("0fa0"), "200a": bytes.fromhex("ff38"), "437c": b"\x0b\xb8"}
    )
    sample = run(engine)[-1]
    assert engine.mode == "22"
    assert engine.conn.sent[0].hex() == "22" + "203213ca100414a6101e11cd14ec203c"
    assert all(1 + 2 <= len(r) <= 1 + 2 * 8 and r[0] == 0x22 for r in engine.conn.sent)
    assert sample["Engine Speed"] == 1000  # big-endian, x / 4
    assert sample["Knock Cyl 1"] == -2  # signed, x / 100
    assert sample["Calc TQ"] == 300  # raw torque / 10
    assert sample["Calc HP"] == round(300 * 4000 / 7127, 2)


@pytest.mark.parametrize("unsupported", ["omit", "refuse"])
def test_unsupported_channels_are_blank_and_the_rest_still_log(tmp_path, unsupported):
    full = run(engine_for(tmp_path / "a"))[-1]
    engine = engine_for(tmp_path / "b", drop=("200a", "39c0"), unsupported=unsupported)
    sample = run(engine)[-1]
    blank = {name for name, value in sample.items() if value is None}
    assert blank == {"Knock Cyl 1", "MAP", "Boost"}  # Boost is calculated from MAP
    assert {k: v for k, v in sample.items() if k not in blank | {"time"}} == {
        k: v for k, v in full.items() if k not in blank | {"time"}
    }
    assert max(len(r) for r in engine._requests_22) == 8  # still packed after splitting
    with open(engine._csv_path, encoding="utf-8") as f:
        header, _zeros, *rows = f.read().splitlines()
    column = header.split(",").index("Knock Cyl 1")
    assert {row.split(",")[column] for row in rows} == {""}


def test_ecu_that_accepts_fewer_identifiers_per_request(tmp_path):
    sample = run(engine_for(tmp_path, max_ids=3))[-1]
    assert None not in sample.values()


def test_wrong_length_in_the_config_only_loses_that_channel(tmp_path):
    engine = engine_for(tmp_path)
    engine.conn.values["2032"] = b"\x01"  # the config says two bytes
    sample = run(engine)[-1]
    assert sample["Airflow"] is None and sample["Engine Speed"] is not None


def test_response_pending_is_waited_for(tmp_path):
    engine = engine_for(tmp_path)
    engine.conn.replies = [b"\x7f\x22\x78", b"\x7f\x22\x78"]
    assert None not in run(engine)[-1].values()


def test_ecu_with_none_of_the_channels(tmp_path):
    engine = engine_for(tmp_path)
    engine.conn.values = {}
    with pytest.raises(RuntimeError, match="supports none of the channels.*7f2231"):
        engine.start()
    assert engine._csv_file is None


def test_no_ecu(tmp_path):
    engine = engine_for(tmp_path)
    engine.conn.connected = False
    with pytest.raises(RuntimeError, match="No response"):
        engine.start()
    assert len(engine.conn.sent) == 1


def test_lost_ecu_logs_nothing_then_recovers(tmp_path):
    engine = engine_for(tmp_path)
    samples = []
    engine.start(fps=50, sample_callback=samples.append)
    wait_until(lambda: samples)
    engine.conn.connected = False
    time.sleep(0.1)
    count = len(samples)
    time.sleep(0.2)
    assert len(samples) == count
    engine.conn.connected = True
    wait_until(lambda: len(samples) > count)
    engine.stop()


@pytest.mark.parametrize("reply", ["", "62", "7f2221", "622032", "62ffff0000", "7e00"])
def test_bad_replies_are_not_logged_as_data(tmp_path, reply):
    engine = engine_for(tmp_path)
    engine.mode = "22"
    engine._requests_22 = [["2032"]]
    engine.conn.replies = [bytes.fromhex(reply)]
    assert engine._poll_once() is None


def test_two_channels_can_share_an_identifier(tmp_path):
    config = write_config(
        tmp_path, "A,V,x,0x2032,1,FALSE,0,1,TRUE,", "B,V,x * 2,0x2032,1,FALSE,0,1,TRUE,"
    )
    engine = engine_for(tmp_path, config)
    engine.conn.values = {"2032": b"\x05"}
    sample = run(engine)[-1]
    assert (sample["A"], sample["B"]) == (5, 10)


def test_through_the_app_with_the_default_config(tmp_path, monkeypatch):
    def connect(engine, *_args, **_kwargs):
        engine.conn = FakeEcu22(ecu_values(engine.params))

    monkeypatch.setattr(LoggerEngine, "connect", connect)
    api = app.Api(os.path.dirname(CONFIG), str(tmp_path))
    assert api.list_param_configs()[0] == "parameters_22.csv"
    assert api.connect("J2534", None, "parameters_22.csv")["ok"]
    assert api.start_logging(20) == {"ok": True}
    wait_until(lambda: api.row_count > 3)
    api.disconnect()


def test_update_adds_new_configs_without_touching_existing_ones(tmp_path, monkeypatch):
    (tmp_path / "parameters_22.csv").write_text("mine")
    monkeypatch.setattr(app, "CONFIGS_DIR", str(tmp_path))
    app._ensure_configs_dir()
    assert (tmp_path / "parameters_22.csv").read_text() == "mine"
    assert (tmp_path / "pid_list_ecu_22.csv").exists()
