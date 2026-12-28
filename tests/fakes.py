"""A scripted ECU connection, so the real engine can be tested without hardware."""

import queue
import random
import struct


class ScriptedConnection:
    """Records every request and answers from a list of replies (None = timeout)."""

    def __init__(self, replies):
        self.sent = []
        self.replies = list(replies)
        self.rxqueue = queue.Queue()
        self.closed = False

    def open(self):
        return self

    def close(self):
        self.closed = True

    def send(self, data):
        self.sent.append(bytes(data))

    def wait_frame(self, timeout=4):
        return self.replies.pop(0) if self.replies else None


def make_reply(params, seed):
    """A valid 3E/HSL poll reply with repeatable pseudo-random channel data."""
    rng = random.Random(seed)
    out = bytearray(b"\x7e")
    for p in params:
        if p["virtual"]:
            continue
        if p["length"] == 4:
            out += struct.pack("<f", rng.uniform(-500, 5000))
        else:
            out += bytes(rng.randrange(256) for _ in range(p["length"]))
    return bytes(out)


class FakeEcu22(ScriptedConnection):
    """Answers mode 22 requests from {identifier: bytes}.

    unsupported="omit" leaves unknown identifiers out of the reply,
    "refuse" answers the whole request with requestOutOfRange.
    """

    def __init__(self, values, unsupported="omit", max_ids=99):
        super().__init__([])
        self.values = values
        self.unsupported = unsupported
        self.max_ids = max_ids
        self.connected = True

    def wait_frame(self, timeout=4):
        if self.replies:
            return self.replies.pop(0)
        if not self.connected:
            return None
        request = self.sent[-1]
        assert request[0] == 0x22
        ids = [request[i : i + 2].hex() for i in range(1, len(request), 2)]
        if len(ids) > self.max_ids:
            return b"\x7f\x22\x13"
        known = [i for i in ids if i in self.values]
        if not known or (self.unsupported == "refuse" and known != ids):
            return b"\x7f\x22\x31"
        return b"\x62" + b"".join(bytes.fromhex(i) + self.values[i] for i in known)
