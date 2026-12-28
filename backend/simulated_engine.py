"""
SimulatedEngine: drop-in stand-in for LoggerEngine that requires no ECU or
interface hardware. Generates smoothly varying synthetic values within each
parameter's ProgMin/ProgMax range so the rest of the app (UI, CSV writer,
Equation/assignment scaling, reported-torque calc) can be built and
exercised without a physical connection.

Subclasses LoggerEngine and overrides only the pieces that talk to real
hardware (connect/disconnect, the HSL setup request, and the per-frame
poll), so everything else -- parameter CSV loading, threading, CSV output,
Equation evaluation for computed/virtual channels, assignment values, and
the HP/TQ calc -- is exercised exactly as it will be against real hardware.

Real (non-virtual) channels are assigned synthetic values directly within
their CSV-declared ProgMin/ProgMax (bypassing Equation, since that column
describes a raw-ECU-integer -> real-unit transform that has no meaning for
synthetic data). Virtual/computed channels (e.g. "Boost", "Calc TQ") still
go through the normal Equation evaluation against the previous frame's
assignment values, exactly as in LoggerEngine, so those keep working too.
"""

import math
import random
import time
from datetime import datetime

from .logger_engine import LoggerEngine


class SimulatedEngine(LoggerEngine):
    def __init__(self, log_dir="./logs"):
        super().__init__(log_dir=log_dir)
        self._sim_start = time.time()
        self._sim_phase = {}
        self._sim_freq = {}

    def connect(self, interface=None, interface_path=None, txid=0x7E0, rxid=0x7E8):
        self.conn = "simulated"  # sentinel: truthy, never used for real I/O

    def disconnect(self):
        self.stop()
        self.conn = None

    def _send_hsl_setup_request(self):
        # No ECU to configure in simulated mode; just seed per-channel
        # sine parameters so each run looks the same and channels don't
        # all move in lockstep.
        rng = random.Random(0)
        self._sim_phase = {
            id(p): rng.uniform(0, math.tau) for p in self.params if not p["virtual"]
        }
        self._sim_freq = {
            id(p): rng.uniform(0.05, 0.3) for p in self.params if not p["virtual"]
        }

    def _poll_once(self):
        t = time.time() - self._sim_start

        for p in self.params:
            if p["virtual"]:
                self._set_pid_value(p, p["value"])
                continue

            lo, hi = p["prog_min"], p["prog_max"]
            if hi < lo:
                lo, hi = hi, lo
            mid = (lo + hi) / 2.0
            amp = max((hi - lo) / 2.0, 0.0)
            freq = self._sim_freq.get(id(p), 0.1)
            phase = self._sim_phase.get(id(p), 0.0)
            noise = random.uniform(-0.03, 0.03) * amp
            val = max(lo, min(hi, mid + amp * math.sin(t * freq + phase) + noise))

            p["raw"] = val
            p["value"] = round(val, 2)
            self.assignment_values["x"] = val

        sample = {"time": datetime.now().isoformat()}
        for p in self.params:
            sample[p["name"]] = p["value"]
        return sample
