#!/usr/bin/env python3
"""Nissan 0x169 LKAS steer frame — standalone builder for bench injection.

Layout (opendbc nissan_common.dbc, big-endian bit numbering):
  bytes 0-2  DESIRED_ANGLE, 18-bit at the top of the 24-bit BE field
             (safety reads GET_BYTES_BE(msg,0,3) >> 6)
             physical = raw * -0.01 + 1310  ->  raw = (1310 - deg) * 100
  byte 3     0x80 (SET_0x80_2)
  byte 4     MAX_TORQUE, 0.01 Nm/LSB  (opendbc safety caps at 100 = 1.00 Nm)
  byte 5     0x80 (SET_0x80)
  byte 6     bits 0-3 COUNTER (0..15), bit 4 (0x10) LKA_ACTIVE
  byte 7     CHECKSUM = CRC-8/J1850 (poly 0x1D, init 0x00, xorout 0xFF) over bytes 0-6

NOT for on-car use without the panda safety layer validating limits.
"""
from __future__ import annotations

POLY = 0x1D


def _crc8_table(poly: int) -> list[int]:
    t = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = ((c << 1) ^ poly) & 0xFF if c & 0x80 else (c << 1) & 0xFF
        t.append(c)
    return t


_CRC8_J1850 = _crc8_table(POLY)


def nissan_checksum(data: bytes) -> int:
    """CRC-8/J1850, init 0x00, xorout 0xFF (matches opendbc car/crc.py mk_crc8_fun)."""
    xor_out, crc = 0xFF, 0x00 ^ 0xFF
    for b in data:
        crc = _CRC8_J1850[crc ^ b]
    return crc ^ xor_out


def build_lkas(angle_deg: float, counter: int, lka_active: bool = True,
               max_torque_nm: float = 0.5) -> bytes:
    raw = int(round((1310.0 - angle_deg) * 100.0)) & 0x3FFFF
    be24 = raw << 6
    frame = bytearray(8)
    frame[0:3] = be24.to_bytes(3, "big")
    frame[3] = 0x80
    frame[4] = max(0, min(255, int(round(max_torque_nm * 100.0))))
    frame[5] = 0x80
    frame[6] = (counter & 0x0F) | (0x10 if lka_active else 0x00)
    frame[7] = nissan_checksum(bytes(frame[:7]))
    return bytes(frame)


def parse_angle(frame: bytes) -> float:
    raw = int.from_bytes(frame[0:3], "big") >> 6
    return raw * -0.01 + 1310.0


if __name__ == "__main__":
    for deg, c in [(0.0, 0), (5.0, 1), (-5.0, 2)]:
        f = build_lkas(deg, c, lka_active=True, max_torque_nm=0.5)
        print(f"deg={deg:+5.1f} cnt={c} -> {f.hex(' ')}  roundtrip={parse_angle(f):+.2f} crc_ok={nissan_checksum(f[:7]) == f[7]}")
