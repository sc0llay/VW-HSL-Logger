# Adapted from VW_Flash (https://github.com/bri3d/VW_Flash), BSD-2-Clause.
# See THIRD_PARTY_NOTICES.md. Changes from upstream: constants import path, lazy
# J2534 import, a clear error for a missing port, and the fallback branch (no
# FakeConnection testdata is vendored here since
# this app's simulated mode is handled entirely in backend/simulated_engine.py,
# not via a byte-for-byte request/response replay connection).

import math

from udsoncan.connections import IsoTPSocketConnection

from typing import Optional

from .. import constants


def stmin_to_isotp(st_min):
    if st_min > 1000000:
        # Greater than 1ms; divide by ms and pass through
        return math.ceil(st_min / 1000000)
    hundreds_of_us = math.ceil(st_min / 100000)
    return 0xF0 + hundreds_of_us


# st_min is in us
def connection_setup(
    interface,
    txid,
    rxid,
    interface_path=None,
    st_min: Optional[int] = 350000,
    dq3xx_hack=False,
):
    if st_min is None:
        st_min = 350000

    params = {"tx_padding": 0x55}

    if interface.startswith("SocketCAN"):
        if interface_path:
            can_interface = interface_path
        else:
            parts = interface.split("_", 1)
            can_interface = parts[1] if len(parts) > 1 else "can0"
        conn = IsoTPSocketConnection(can_interface, rxid=rxid, txid=txid, params=params)
        conn.tpsock.set_opts(txpad=0x55, tx_stmin=st_min)
    elif interface == "J2534":
        # Windows only, so a failure here must reach the user, not a hidden console
        try:
            from .j2534_connection import J2534Connection
        except ImportError as exc:
            raise RuntimeError("J2534 is only available on Windows (%s)" % exc) from exc

        if interface_path:
            conn = J2534Connection(
                windll=interface_path,
                rxid=rxid,
                txid=txid,
                st_min=stmin_to_isotp(st_min),
            )
        else:
            conn = J2534Connection(
                windll=constants.j2534DLL,
                rxid=rxid,
                txid=txid,
                st_min=stmin_to_isotp(st_min),
            )

    elif interface.startswith("USBISOTP"):
        from .usb_isotp_connection import USBISOTPConnection

        if interface_path:
            device_address = interface_path
        elif "_" in interface:
            device_address = interface.split("_")[1]
        else:
            raise ValueError("Enter the serial port of the USB-ISOTP adapter, e.g. COM5")

        conn = USBISOTPConnection(
            interface_name=device_address,
            rxid=rxid,
            txid=txid,
            tx_stmin=int(st_min / 1000),
            dq3xx_hack=dq3xx_hack,
        )
    else:
        raise ValueError(
            "Unknown interface %r. Expected 'J2534', 'USBISOTP_<port>', or "
            "'SocketCAN_<iface>'. Simulated mode is handled by LoggerEngine "
            "directly and should never reach connection_setup()." % interface
        )

    return conn
