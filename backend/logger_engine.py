"""
LoggerEngine: ECU-side HSL/3E polling protocol adapted from VW_Flash's
lib/simos_hsl.py (BSD-2-Clause; see THIRD_PARTY_NOTICES.md). It reproduces
that file's request/response protocol byte-for-byte (the "3E32"/"3E02" setup
request that defines a list of RAM addresses on the ECU, followed by
"3e33"/"3e04" bulk-read polling, decoded with the same little-endian /
Signed / 4-byte-float rules and the same Equation-based scaling), its
standard-UDS "22" ReadDataByIdentifier mode (big-endian, eight identifiers per
request), which works on stock and patched ECUs alike, and its
CSV log format, so log files stay drop-in compatible with tools built around
simos_hsl.py's output.

Differences from upstream simos_hsl.py:
  - No TUI/gauge drawing, no interactive keyboard thread, no TCP JSON
    server. Decoded samples are handed to a caller-supplied callback so a
    UI layer can consume them instead.
  - The "Enabled" column (present in the parameter CSVs but unused by
    upstream simos_hsl.py) is honored here: disabled rows are dropped
    entirely at load time, which also shrinks the ECU request payload.
  - The mode is chosen from the config: 4-digit addresses are "22"
    identifiers, 8-digit ones are RAM addresses for "HSL".
  - In "22" mode, identifiers the ECU does not support are found when logging
    starts and left out, so one of them cannot blank its whole request. Their
    channels have no value (None) instead of a made-up 0.
  - The reported-torque HP/TQ math channel (upstream's calcHP mode
    "reported", which the shipped CSVs' "Calc TQ"/"Calc HP" rows expect)
    is kept. The accelerometer-based HP/TQ mode and the log-trigger config
    file are not ported (deferred future work, along with further math
    channels).
  - Equations go through backend/equation.py instead of eval(), because
    parameter CSVs are shared between users.
"""

import csv
import glob
import io
import logging
import math
import os
import queue
import re
import struct
import threading
import time
from datetime import datetime
from typing import Callable, Optional

from .connections.connection_setup import connection_setup
from .equation import evaluate

logger = logging.getLogger("LoggerEngine")

# The USB-ISOTP connection waits up to 10 s for a reply, whatever it is asked.
LONGEST_REPLY_WAIT = 11
WARNING_INTERVAL = 5

IDS_PER_REQUEST = 8  # as upstream
RESPONSE_PENDING = b"\x7f\x22\x78"
WRONG_SIZE = (b"\x7f\x22\x13", b"\x7f\x22\x14")  # request or reply too long


def _safe_float(value, default=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _read_config(path):
    """Return (text, encoding). Shipped CSVs are UTF-8, Excel may add a BOM or
    save as cp1252."""
    with open(path, "rb") as f:
        data = f.read()
    try:
        return data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), "cp1252"


def list_available_configs(configs_dir):
    """Return sorted basenames of parameter CSVs found in configs_dir."""
    return sorted(
        os.path.basename(p) for p in glob.glob(os.path.join(glob.escape(configs_dir), "*.csv"))
    )


class LoggerEngine:
    def __init__(self, log_dir="./logs"):
        self.log_dir = log_dir
        self.conn = None
        self.mode = "HSL"  # "22", or "3E"/"HSL" for the ECU-side bulk-read variants
        self.params = []  # ordered list of dicts, one per enabled CSV row
        self.assignments = {}  # assign-name -> index into self.params
        self.assignment_values = {}
        self.memory_offset = 0xB001E700
        self._requests_22 = []  # lists of identifiers, one list per request

        self.last_error = None  # why the poll thread ended by itself, if it did

        self._kill = threading.Event()  # replaced for every run, see start()
        self._poll_thread = None
        self._resync = True
        self._last_warning = None
        self._sample_callback: Optional[Callable[[dict], None]] = None
        self._csv_file = None
        self._csv_path = None
        self._encoding = "utf-8"
        self._fps = 20

    # ---------------------------------------------------------------- #
    # Parameter CSV loading
    # ---------------------------------------------------------------- #

    def load_param_csv(self, path):
        """Load a VW_Flash-format HSL parameter CSV (Name, Unit, Equation,
        Address, Length, Signed, ProgMin, ProgMax, WarnMin, WarnMax,
        Enabled, Assign To, ...). Rows with Enabled != TRUE are dropped."""
        params = []
        assignments = {}
        text, encoding = _read_config(path)
        reader = csv.DictReader(io.StringIO(text, newline=""))
        for row in reader:
            try:
                param = self._parse_row(row)
            except (AttributeError, KeyError, ValueError) as exc:
                raise ValueError(
                    "%s, line %d: missing or invalid value (%s)"
                    % (os.path.basename(path), reader.line_num, exc)
                ) from exc
            if param is None:
                continue

            assign_to = (row.get("Assign To") or "").strip().lower()
            if assign_to and assign_to not in ("x", "e"):
                assignments[assign_to] = len(params)
            params.append(param)

        if not params:
            raise ValueError("No enabled parameters found in %s" % path)

        self._encoding = encoding
        self.params = params
        self.assignments = assignments
        self.assignment_values = {}
        logger.info(
            "Loaded %d enabled parameters (%d assigned) from %s",
            len(params),
            len(assignments),
            path,
        )
        return params

    @staticmethod
    def _parse_row(row):
        """Turn one CSV row into a parameter dict, or None if it is disabled."""
        if (row.get("Enabled") or "TRUE").strip().upper() != "TRUE":
            return None
        address = row["Address"].strip().lower().replace("0x", "")
        return {
            "name": row["Name"].strip(),
            "unit": (row.get("Unit") or "").strip(),
            "equation": row["Equation"].strip().lower(),
            "address": address,
            "length": int(row["Length"]),
            "signed": row["Signed"].strip().upper() == "TRUE",
            "prog_min": _safe_float(row.get("ProgMin"), 0.0),
            "prog_max": _safe_float(row.get("ProgMax"), 0.0),
            "warn_min": _safe_float(row.get("WarnMin")),
            "warn_max": _safe_float(row.get("WarnMax")),
            "virtual": address in ("ffff", "ffffffff"),
            "value": 0.0,
            "raw": 0.0,
        }

    # ---------------------------------------------------------------- #
    # Connection
    # ---------------------------------------------------------------- #

    def connect(self, interface, interface_path=None, txid=0x7E0, rxid=0x7E8):
        self.conn = connection_setup(interface, txid=txid, rxid=rxid, interface_path=interface_path)
        try:
            self.conn.open()
        except Exception:
            conn, self.conn = self.conn, None
            try:
                conn.close()
            except Exception:
                logger.debug("Clean-up after failed open", exc_info=True)
            raise
        logger.info("Connected via %s (%s)", interface, interface_path)

    def disconnect(self):
        self.stop()
        if self.conn is not None:
            self.conn.close()
            self.conn = None
            logger.info("Disconnected")

    # ---------------------------------------------------------------- #
    # Logging control
    # ---------------------------------------------------------------- #

    def start(
        self,
        mode=None,
        fps=20,
        sample_callback: Optional[Callable[[dict], None]] = None,
        csv_enabled=True,
        log_prefix="Logging_",
    ):
        if not self.params:
            raise RuntimeError("No parameter CSV loaded")
        if self.conn is None:
            raise RuntimeError("Not connected")
        if self._poll_thread is not None:
            # After stop(), the previous run may still be waiting for a reply.
            # Starting now would put two threads on one ECU link.
            if self._kill.is_set():
                self._poll_thread.join(timeout=LONGEST_REPLY_WAIT)
            if self._poll_thread.is_alive():
                raise RuntimeError("Already running")
            self._poll_thread = None

        self.mode = (mode or self.config_mode()).upper()
        self._fps = fps if fps and fps > 0 else 0
        self._sample_callback = sample_callback
        self._kill = threading.Event()
        self._resync = True
        self._last_warning = None
        self.last_error = None

        self._prepare_ecu()

        self._close_csv()  # still open if the last run ended with an error
        if csv_enabled:
            self._open_csv(log_prefix)

        self._poll_thread = threading.Thread(
            target=self._poll_loop, args=(self._kill,), daemon=True
        )
        self._poll_thread.start()
        logger.info("Logging started: mode=%s fps=%s", self.mode, fps)

    def stop(self):
        self._kill.set()
        if self._poll_thread is not None:
            self._poll_thread.join(timeout=2)
            if not self._poll_thread.is_alive():
                self._poll_thread = None
        self._close_csv()
        logger.info("Logging stopped")

    # ---------------------------------------------------------------- #
    # Protocol internals (ported from simos_hsl.py main() / getParamsHSL())
    # ---------------------------------------------------------------- #

    def config_mode(self):
        """The mode the loaded config is written for."""
        real = [p for p in self.params if not p["virtual"]]
        return "22" if real and all(len(p["address"]) == 4 for p in real) else "HSL"

    def _prepare_ecu(self):
        if self.mode == "22":
            self._find_supported_ids()
        else:
            self._send_hsl_setup_request()

    def _send_hsl_setup_request(self):
        prefix = "3E02" if self.mode == "HSL" else "3E32"

        param_list = ""
        for p in self.params:
            if p["virtual"]:
                continue
            if not re.fullmatch("[0-9a-f]{8}", p["address"]) or not 1 <= p["length"] <= 9:
                raise ValueError(
                    "%s: address %s cannot be read. A config needs 4-digit "
                    "addresses (mode 22) or 8-digit addresses (HSL), not a mix."
                    % (p["name"], p["address"])
                )
            param_list += "0%d%s" % (p["length"], p["address"])
        param_list += "00"

        full_request = "%s%08x%04x%s" % (
            prefix,
            self.memory_offset,
            len(param_list) // 2,
            param_list,
        )
        logger.debug("Sending HSL setup request: %s", full_request)
        results = self._send_raw(bytes.fromhex(full_request))
        if results is None or results.hex()[0:2].lower() != "7e":
            raise RuntimeError(
                "ECU rejected HSL setup request: %s. HSL configs need a patched ECU "
                "and must match its software. A mode 22 config such as "
                "parameters_22.csv also works on a stock ECU."
                % (results.hex() if results else "no response")
            )
        logger.debug("HSL list created: %s", results.hex())

    # ---- mode 22 (ported from simos_hsl.py getParams22() / reqParams22()) ----

    def _find_supported_ids(self):
        """Read every identifier once and keep those the ECU answers.

        An ECU may leave an unsupported identifier out of its reply or refuse
        the whole request because of it, so refused requests are split.
        """
        ids = []
        for p in self.params:
            if p["virtual"]:
                continue
            if not re.fullmatch("[0-9a-f]{4}", p["address"]) or p["length"] < 1:
                raise ValueError(
                    "%s: address %s cannot be read in mode 22" % (p["name"], p["address"])
                )
            if p["address"] not in ids:
                ids.append(p["address"])

        pending = self._chunks(ids)
        accepted = []
        supported = set()
        split = too_long = False
        last_refusal = b""
        while pending:
            request = pending.pop(0)
            reply = self._request_22(request)
            if reply is None:
                raise RuntimeError("No response from ECU")
            values = self._parse_22(request, reply)
            if values:
                accepted.append([i for i in request if i in values])
                supported.update(values)
            elif len(request) > 1:
                split = True
                too_long = too_long or reply.startswith(WRONG_SIZE)
                middle = len(request) // 2
                pending[:0] = [request[:middle], request[middle:]]
            else:
                last_refusal = reply

        if not supported:
            raise RuntimeError(
                "The ECU supports none of the channels in this config (last reply: %s)"
                % (last_refusal.hex() or "empty")
            )
        if split and not too_long:
            accepted = self._chunks([i for i in ids if i in supported])
        self._requests_22 = accepted
        missing = [p["name"] for p in self.params if p["address"] in set(ids) - supported]
        if missing:
            logger.warning("Not supported by this ECU, left blank: %s", ", ".join(missing))

    @staticmethod
    def _chunks(ids):
        return [ids[i : i + IDS_PER_REQUEST] for i in range(0, len(ids), IDS_PER_REQUEST)]

    def _request_22(self, ids):
        reply = self._send_raw(bytes.fromhex("22" + "".join(ids)))
        for _ in range(5):
            if reply != RESPONSE_PENDING:
                break
            reply = self.conn.wait_frame(timeout=4)  # the real reply is on its way
            self._resync = reply is None
        return reply

    def _parse_22(self, ids, reply):
        """Return {identifier: bytes}, or None if this is not a valid answer to ids."""
        if reply[:1] != b"\x62":
            return None
        lengths = {p["address"]: p["length"] for p in reversed(self.params)}
        values = {}
        position = 1
        while position < len(reply):
            identifier = reply[position : position + 2].hex()
            if identifier not in ids:
                return None
            end = position + 2 + lengths[identifier]
            if end > len(reply):
                return None
            values[identifier] = reply[position + 2 : end]
            position = end
        return values

    def _poll_22(self):
        values = {}
        for request in self._requests_22:
            if self._kill.is_set():
                return None
            reply = self._request_22(request)
            if reply is None:
                self._warn("No response from ECU")
                return None
            part = self._parse_22(request, reply)
            if part is None:
                self._warn("Invalid response from ECU: %s", reply.hex() or "empty")
                return None
            values.update(part)
        if not values:
            self._warn("ECU sent no channel data")
            return None

        for p in self.params:
            if p["virtual"]:
                self._set_pid_value(p, p["value"])
            elif p["address"] in values:
                raw = int.from_bytes(values[p["address"]], "big", signed=p["signed"])
                self._set_pid_value(p, raw)
            else:
                p["raw"] = p["value"] = None
        return self._make_sample()

    def _make_sample(self):
        sample = {"time": datetime.now().isoformat()}
        for p in self.params:
            sample[p["name"]] = p["value"]
        return sample

    def _send_raw(self, data, timeout=4):
        if self._resync:
            # A reply that arrives after its timeout would otherwise be taken
            # as the answer to this request, and to every one after it.
            self._discard_queued_replies()
        self.conn.send(data)
        results = self.conn.wait_frame(timeout=timeout)
        self._resync = results is None
        return results

    def _discard_queued_replies(self):
        rxqueue = getattr(self.conn, "rxqueue", None)
        try:
            while rxqueue is not None:
                rxqueue.get_nowait()
        except queue.Empty:
            pass

    def _warn(self, message, *args):
        # Rate limited: a lost ECU would otherwise fill app.log at poll rate.
        now = time.monotonic()
        if self._last_warning is None or now - self._last_warning >= WARNING_INTERVAL:
            self._last_warning = now
            logger.warning(message, *args)

    def _poll_loop(self, kill):
        try:
            self._poll_until(kill)
        except Exception as exc:
            logger.exception("Logging stopped by an error")
            self.last_error = str(exc) or type(exc).__name__

    def _poll_until(self, kill):
        next_frame_time = time.time()
        delay = (1 / self._fps) if self._fps else 0.0
        while not kill.is_set():
            now = time.time()
            if now < next_frame_time:
                time.sleep(min(0.005, next_frame_time - now))
                continue
            next_frame_time += delay
            if next_frame_time < now:
                next_frame_time = now

            try:
                sample = self._poll_once()
            except Exception as exc:
                self._warn("Poll error: %s", exc)
                continue

            if sample is None or kill.is_set():
                continue

            self._set_assignment_values()
            self._calc_torque_hp()

            if self._csv_file:
                self._write_csv_row(sample)
            if self._sample_callback:
                self._sample_callback(sample)

    def _poll_once(self):
        if self.mode == "22":
            return self._poll_22()

        logger_prefix = "3e33"
        logger_suffix = ""
        if self.mode == "HSL":
            logger_prefix = "3e04"
            logger_suffix = "FFFF"

        request = "%s%08x%s" % (logger_prefix, self.memory_offset, logger_suffix)
        results = self._send_raw(bytes.fromhex(request))
        if results is None:
            self._warn("No response from ECU")
            return None
        if len(results) < 2 or results.startswith(b"\x7f\x3e"):
            # Empty: the interface was lost. 7F 3E xx: the ECU refused the
            # request. Neither holds channel data.
            self._warn("Invalid response from ECU: %s", results.hex() or "empty")
            return None

        hexresults = results.hex()[2:]  # drop the 1-byte 3E-response-mode echo

        for p in self.params:
            if p["virtual"]:
                self._set_pid_value(p, p["value"])
                continue
            if hexresults == "":
                break

            n = p["length"] * 2
            val, hexresults = hexresults[:n], hexresults[n:]

            raw_bytes = bytes.fromhex(val)
            if p["length"] == 4:
                rawval = struct.unpack("<f", raw_bytes.ljust(4, b"\0"))[0]
            else:
                rawval = int.from_bytes(raw_bytes, "little", signed=p["signed"])

            self._set_pid_value(p, rawval)

        return self._make_sample()

    def _set_pid_value(self, param, raw):
        self.assignment_values["x"] = raw
        param["raw"] = raw
        try:
            param["value"] = round(evaluate(param["equation"], self.assignment_values), 2)
        except Exception:
            # Blank if it depends on a channel this ECU does not have
            names = re.findall(r"[a-z_]\w*", param["equation"])
            blank = any(self.assignment_values.get(n, 0) is None for n in names)
            param["value"] = None if blank else 0.0

    def _set_assignment_values(self):
        for name, idx in self.assignments.items():
            self.assignment_values[name] = self.params[idx]["value"]

    def _calc_torque_hp(self):
        # Reported-torque math channel (matches simos_hsl.py's calcHP == 1
        # "Reported TQ" mode) — the shipped CSVs' "Calc TQ"/"Calc HP" rows
        # (Equation "tq" / "hp") read these on the *next* frame, mirroring
        # upstream's one-frame-lagged assignment ordering.
        if "rpm" not in self.assignments or "tq_rep" not in self.assignments:
            return
        try:
            rpm = self.params[self.assignments["rpm"]]["raw"]
            tq = self.params[self.assignments["tq_rep"]]["raw"]
            if rpm is None or tq is None:
                self.assignment_values["tq"] = self.assignment_values["hp"] = None
                return
            tq /= 10.0 if self.mode == "22" else 32.0
            self.assignment_values["tq"] = tq
            self.assignment_values["hp"] = tq * rpm / 7127.0
        except Exception:
            self.assignment_values["tq"] = 0.0
            self.assignment_values["hp"] = 0.0

    # ---------------------------------------------------------------- #
    # CSV output (matches simos_hsl.py's writeCSV format)
    # ---------------------------------------------------------------- #

    def _open_csv(self, log_prefix):
        os.makedirs(self.log_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = os.path.join(self.log_dir, log_prefix + ts)
        self._csv_path = base + ".csv"
        n = 2
        while os.path.exists(self._csv_path):  # two logs within one second
            self._csv_path = "%s-%d.csv" % (base, n)
            n += 1
        header = "Time," + ",".join(p["name"] for p in self.params)
        divider = "0," + ",".join("0" for _ in self.params)
        self._csv_file = open(self._csv_path, "a", newline="", encoding=self._encoding)
        self._csv_file.write(header + "\n")
        self._csv_file.write(divider + "\n")
        logger.info("Opened log file: %s", self._csv_path)

    def _write_csv_row(self, sample):
        row = (
            sample["time"]
            + ","
            + ",".join(
                "" if sample[p["name"]] is None else str(sample[p["name"]]) for p in self.params
            )
        )
        self._csv_file.write(row + "\n")
        self._csv_file.flush()

    def _close_csv(self):
        if self._csv_file:
            self._csv_file.close()
            logger.info("Closed log file: %s", self._csv_path)
            self._csv_file = None
