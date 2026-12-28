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
