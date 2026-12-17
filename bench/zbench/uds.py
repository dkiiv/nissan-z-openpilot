"""Minimal UDS-over-ISO-TP diagnostics for the bench CANable (no extra deps).

Implements just enough ISO-TP (single-frame TX, single/multi-frame RX with
flow control) for diagnostic requests to Nissan modules. The Z EPS module
("EPS/DAST 3") is expected at 0x742 -> 0x762 (to be confirmed on the bench).
"""
from __future__ import annotations

import time
from typing import Callable, Iterable, Optional

import can

from .clock import now

DEFAULT_TX_ID = 0x742
DEFAULT_RX_ID = 0x762
NISSAN_RX_OFFSET = 0x20


def _isotp_sf(bus, tx_id: int, payload: bytes) -> None:
    if len(payload) > 7:
        raise ValueError("request payload must fit in one ISO-TP single frame (<=7 bytes)")
    data = bytes([len(payload)]) + payload + bytes(7 - len(payload))
    bus.send(can.Message(arbitration_id=tx_id, data=data, is_extended_id=False))


def isotp_request(bus, tx_id: int, rx_id: int, payload: bytes,
                  timeout: float = 0.5) -> Optional[bytes]:
    """Send one UDS request, return the reassembled response payload or None."""
    _isotp_sf(bus, tx_id, payload)
    deadline = now() + timeout
    buf = bytearray()
    total: Optional[int] = None
    while now() < deadline:
        wait = min(0.05, max(0.0, deadline - now()))
        msg = bus.recv(timeout=wait)
        if msg is None:
            continue
        if msg.is_extended_id or msg.arbitration_id != rx_id:
            continue
        d = bytes(msg.data)
        if len(d) < 8:
            continue
        pci = d[0] >> 4
        if pci == 0:
            n = d[0] & 0x0F
            if 1 <= n <= 7:
                return d[1:1 + n]
        elif pci == 1:
            total = ((d[0] & 0x0F) << 8) | d[1]
            buf = bytearray(d[2:8])
            # Flow control: continue to send (FS=0), block size 0, STmin 0 ms
            bus.send(can.Message(arbitration_id=tx_id,
                                 data=bytes([0x30, 0x00, 0x00, 0, 0, 0, 0, 0]),
                                 is_extended_id=False))
        elif pci == 2:
            if total is None:
                continue
            buf.extend(d[1:8])
            if len(buf) >= total:
                return bytes(buf[:total])
    return None


def format_uds(resp: Optional[bytes]) -> str:
    if resp is None:
        return "no response"
    return " ".join(f"{b:02X}" for b in resp)


def is_negative_response(resp: bytes) -> bool:
    return len(resp) >= 3 and resp[0] == 0x7F


def format_dtc_record(rec: bytes) -> str:
    """Decode a 4-byte DTCAndStatusRecord: 3-byte DTC (2-byte code + FTB) + status."""
    if len(rec) < 4:
        return rec.hex(" ").upper()
    b0, b1, b2, status = rec[0], rec[1], rec[2], rec[3]
    letter = "PCBU"[(b0 >> 6) & 0x03]
    d1 = (b0 >> 4) & 0x03
    d2 = b0 & 0x0F
    d3 = (b1 >> 4) & 0x0F
    d4 = b1 & 0x0F
    return f"{letter}{d1}{d2:X}{d3:X}{d4:X}-{b2:02X} (status=0x{status:02X})"


def probe(
    bus,
    tx_id: int = DEFAULT_TX_ID,
    rx_id: int = DEFAULT_RX_ID,
    timeout: float = 0.5,
    dids: Iterable[int] = (0xF187, 0xF190, 0xF18A, 0xF195),
    read_dtc: bool = True,
    extended_session: bool = True,
    out: Callable[[str], None] = print,
) -> dict:
    """Run a benign UDS discovery pass against one request/response pair."""
    result: dict = {"tx_id": tx_id, "rx_id": rx_id, "tester_present": None,
                    "session_default": None, "session_extended": None,
                    "dids": {}, "dtc": None}
    out(f"UDS probe 0x{tx_id:03X} -> 0x{rx_id:03X} (timeout {timeout:.2f}s)")

    resp = isotp_request(bus, tx_id, rx_id, bytes([0x3E, 0x00]), timeout)
    result["tester_present"] = resp
    out(f"  TesterPresent 3E 00           -> {format_uds(resp)}")

    resp = isotp_request(bus, tx_id, rx_id, bytes([0x10, 0x01]), timeout)
    result["session_default"] = resp
    out(f"  Default session 10 01         -> {format_uds(resp)}")

    if extended_session:
        resp = isotp_request(bus, tx_id, rx_id, bytes([0x10, 0x03]), timeout)
        result["session_extended"] = resp
        out(f"  Extended session 10 03        -> {format_uds(resp)}")
        if resp and not is_negative_response(resp) and resp[0] == 0x50:
            isotp_request(bus, tx_id, rx_id, bytes([0x10, 0x01]), timeout)

    for did in dids:
        req = bytes([0x22, (did >> 8) & 0xFF, did & 0xFF])
        resp = isotp_request(bus, tx_id, rx_id, req, timeout)
        result["dids"][did] = resp
        if resp and len(resp) >= 3 and resp[0] == 0x62 and resp[1] == req[1] and resp[2] == req[2]:
            payload = resp[3:]
            ascii_txt = "".join(chr(c) if 32 <= c < 127 else "." for c in payload)
            out(f"  ReadDID 0x{did:04X}               -> {format_uds(resp)}  [{ascii_txt}]")
        else:
            out(f"  ReadDID 0x{did:04X}               -> {format_uds(resp)}")

    if read_dtc:
        resp = isotp_request(bus, tx_id, rx_id, bytes([0x19, 0x02]), timeout)
        result["dtc"] = resp
        out(f"  ReadDTC 19 02                 -> {format_uds(resp)}")
        if resp and len(resp) >= 3 and resp[0] == 0x59 and resp[1] == 0x02:
            body = resp[3:]
            if len(body) < 4:
                out("    no DTCs reported")
            else:
                for i in range(0, len(body) - 3, 4):
                    out(f"    {format_dtc_record(body[i:i + 4])}")
    return result


def sweep(bus, start_id: int, end_id: int, rx_offset: int = NISSAN_RX_OFFSET,
          timeout: float = 0.15, out: Callable[[str], None] = print) -> list[int]:
    """Probe a range of request IDs with TesterPresent; return responding IDs."""
    responders: list[int] = []
    out(f"UDS sweep 0x{start_id:03X}..0x{end_id:03X} (rx = req + 0x{rx_offset:X})")
    for req_id in range(start_id, end_id + 1):
        rx_id = req_id + rx_offset
        resp = isotp_request(bus, req_id, rx_id, bytes([0x3E, 0x00]), timeout)
        if resp is not None:
            responders.append(req_id)
            out(f"  0x{req_id:03X} -> 0x{rx_id:03X}: {format_uds(resp)}")
    if not responders:
        out("  no responders in range")
    return responders
