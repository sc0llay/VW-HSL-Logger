"""J2534 call order and error paths, using a stand-in for the vendor DLL."""

import ctypes
import queue
import time

import pytest

if not hasattr(ctypes, "WINFUNCTYPE"):  # Windows only; never called here
    ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE

from backend.connections import j2534, j2534_connection
from backend.connections.j2534 import Error_ID, Ioctl_ID, Ioctl_Parameters

OK = Error_ID.ERR_SUCCESS


class FakeInterface:
    fail_at = None

    def __init__(self, windll, rxid, txid):
        self.calls = []
        self.reads = queue.Queue()
        FakeInterface.last = self

    def _call(self, name, *args):
        self.calls.append((name, *args))
        return Error_ID.ERR_DEVICE_NOT_CONNECTED if name == self.fail_at else OK

    def PassThruOpen(self):
        return self._call("open"), 1

    def PassThruReadVersion(self, device):
        text = ctypes.create_string_buffer(b"1")
        return self._call("version"), text, text, text

    def PassThruConnect(self, device, protocol, baudrate):
        return self._call("connect", protocol, baudrate), 2

    def PassThruStartMsgFilter(self, channel, protocol):
        return self._call("filter", protocol)

    def PassThruIoctl(self, Handle, IoctlID, ioctlInput=None):
        if ioctlInput is None:
            return self._call("ioctl", IoctlID)
        return self._call(
            "ioctl", IoctlID, Ioctl_Parameters(ioctlInput.Parameter), ioctlInput.Value
        )

    def PassThruGetLastError(self):
        return ctypes.create_string_buffer(b"no device")

    def PassThruReadMsgs(self, channel, protocol, count, timeout):
        try:
            return self.reads.get(timeout=0.005)
        except queue.Empty:
            return None, None, 0

    def PassThruDisconnect(self, channel):
        return self._call("disconnect")

    def PassThruClose(self, device):
        return self._call("close")


@pytest.fixture(autouse=True)
def fake_interface(monkeypatch):
    monkeypatch.setattr(j2534_connection, "J2534", FakeInterface)
    monkeypatch.setattr(FakeInterface, "fail_at", None)


def connect():
    return j2534_connection.J2534Connection("x.dll", rxid=0x7E8, txid=0x7E0, st_min=0xF4)


def test_call_order_is_unchanged_from_upstream():
    conn = connect().open()
    conn.close()
    assert FakeInterface.last.calls == [
        ("open",),
        ("version",),
        ("connect", 6, 500000),
        ("filter", 6),
        ("ioctl", Ioctl_ID.CLEAR_RX_BUFFER),
        ("ioctl", Ioctl_ID.SET_CONFIG, Ioctl_Parameters.ISO15765_STMIN, 0),
        ("ioctl", Ioctl_ID.GET_CONFIG, Ioctl_Parameters.ISO15765_BS, 0),
        ("ioctl", Ioctl_ID.SET_CONFIG, Ioctl_Parameters.STMIN_TX, 0xF4),
        ("disconnect",),
        ("close",),
    ]


@pytest.mark.parametrize("step,closes", [("open", False), ("connect", True), ("filter", True)])
def test_missing_adapter_is_an_error(monkeypatch, step, closes):
    monkeypatch.setattr(FakeInterface, "fail_at", step)
    with pytest.raises(RuntimeError, match="ERR_DEVICE_NOT_CONNECTED no device"):
        connect()
    assert (FakeInterface.last.calls[-1] == ("close",)) is closes


def test_only_real_replies_are_queued():
    conn = connect()
    reads = conn.interface.reads
    reads.put((Error_ID.ERR_DEVICE_NOT_CONNECTED, b"", 0))
    reads.put((Error_ID.ERR_FAILED, None, 0))
    reads.put((OK, b"\x7e\x01", 1))
    conn.open()
    try:
        assert conn.wait_frame(timeout=2) == b"\x7e\x01"
        time.sleep(0.05)
        assert conn.rxqueue.empty()
    finally:
        conn.close()


@pytest.mark.parametrize(
    "code,rx_status,size,expected",
    [
        (0x00, 0, 6, (OK, b"\x7e\x01")),
        (0x10, 0, 0, (None, None)),
        (0x08, 2, 0, (Error_ID.ERR_DEVICE_NOT_CONNECTED, None)),
        (0x12345, 2, 0, (Error_ID.ERR_FAILED, None)),
    ],
)
def test_read_result_handling(monkeypatch, code, rx_status, size, expected):
    def read(channel, message, count, timeout):
        msg = message._obj
        msg.RxStatus, msg.DataSize = rx_status, size
        msg.Data[4], msg.Data[5] = 0x7E, 0x01
        return code

    monkeypatch.setattr(j2534, "dllPassThruReadMsgs", read, raising=False)
    interface = object.__new__(j2534.J2534)
    assert interface.PassThruReadMsgs(1, 6)[:2] == expected
