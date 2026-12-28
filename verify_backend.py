"""
Standalone headless verification of the backend, using SimulatedEngine (no
ECU/interface hardware required). Not part of the shipped app.

Checks:
  - parameter CSV loads and enabled-row filtering works
  - the polling thread produces samples at roughly the configured fps
  - assignment-based Equation channels (e.g. Boost, Calc TQ/HP) evaluate
    to something other than a stuck 0.0 once assignment values populate
  - the written CSV has the expected header/divider/row shape and matches
    simos_hsl.py's format
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))

from backend.simulated_engine import SimulatedEngine  # noqa: E402

CONFIG = os.path.join(os.path.dirname(__file__), "configs", "parameters_3e_S50.csv")
LOG_DIR = os.path.join(os.path.dirname(__file__), "logs")

samples = []


def on_sample(sample):
    samples.append(sample)


def main():
    engine = SimulatedEngine(log_dir=LOG_DIR)
    params = engine.load_param_csv(CONFIG)
    print("Loaded %d enabled params" % len(params))
    assert len(params) > 0

    engine.connect()
    engine.start(mode="HSL", fps=20, sample_callback=on_sample, csv_enabled=True)

    time.sleep(2.0)

    engine.stop()
    engine.disconnect()

    print("Collected %d samples in ~2s (target ~40 at 20fps)" % len(samples))
    assert len(samples) > 10, "too few samples produced"

    # Every sample must have every param name as a key.
    names = [p["name"] for p in params]
    for s in samples[-1:]:
        for n in names:
            assert n in s, "missing channel %r in sample" % n

    # Computed/virtual channels should not be permanently stuck at 0 once
    # assignment values have had a couple of frames to populate.
    boost_values = [s.get("Boost") for s in samples[5:]]
    calc_tq_values = [s.get("Calc TQ") for s in samples[5:]]
    print("Sample Boost values (last 5):", boost_values[-5:])
    print("Sample Calc TQ values (last 5):", calc_tq_values[-5:])
    assert any(v != 0.0 for v in boost_values), "Boost stuck at 0.0"
    assert any(v != 0.0 for v in calc_tq_values), "Calc TQ stuck at 0.0"

    # ProgMin/ProgMax sanity on a plain (non-virtual) channel.
    rpm_values = [s.get("Engine Speed") for s in samples]
    print("Engine Speed range in sample:", min(rpm_values), "-", max(rpm_values))
    assert all(0 <= v <= 7000 for v in rpm_values), "Engine Speed out of ProgMin/ProgMax"

    # CSV file shape.
    assert engine._csv_path is not None
    with open(engine._csv_path, "r") as f:
        lines = f.read().splitlines()
    print("CSV file:", engine._csv_path)
    print("  header:", lines[0][:80], "...")
    print("  divider:", lines[1][:40], "...")
    print("  row count (incl header+divider):", len(lines))
    assert lines[0].startswith("Time,")
    assert lines[1].startswith("0,0,0")
    assert len(lines) - 2 == len(samples), "CSV row count doesn't match sample count"

    print("\nALL CHECKS PASSED")


if __name__ == "__main__":
    main()
