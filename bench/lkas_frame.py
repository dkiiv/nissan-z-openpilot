#!/usr/bin/env python3
"""Nissan LKAS 0x169 steer frame + 0x185 steer-status codec for bench use.

0x169 LKAS layout (opendbc nissan_common DBC, BO_ 361, big-endian/Motorola):
  bytes 0-2  DESIRED_ANGLE, 18-bit at the top of the 24-bit BE field
             (opendbc safety reads GET_BYTES_BE(msg,0,3) >> 6)
             physical deg = raw * -0.01 + 1310  ->  raw = (1310 - deg) * 100
  byte 3     SET_0x80_2 = 0x80
  byte 4     MAX_TORQUE, 0.01 Nm/LSB (opendbc nissan.h caps at 100 = 1.00 Nm)
  byte 5     SET_0x80 = 0x80
  byte 6     bits 0-3 COUNTER (0..15), bit 4 (0x10) LKA_ACTIVE
  byte 7     CHECKSUM = CRC-8/J1850 (poly 0x1D, init 0x00, xorout 0xFF) over bytes 0-6
             (matches opendbc nissan_checksum = mk_crc8_fun(CRC8J1850, 0x00, 0xFF))

0x185 STEER_TORQUE_SENSOR layout (opendbc nissan_common DBC, BO_ 389):
  STEER_TORQUE_DRIVER  7|12@0+  (-0.01, 20.47)  Nm
  STEER_ANGLE         23|18@0+  (-0.01, 1310)   deg
  LKAS_ACTIVE         37|1@0+
  STEER_TORQUE_LKAS   47|8@0+   raw
  COUNTER             51|4@0+
  LKAS_STATUS         55|4@0+   5=INACTIVE 6=ACTIVE 9=FAULT (two redundant 2-bit halves)
  CHECKSUM            63|8@0+

NOT for on-car use without the panda safety layer validating limits.
"""
from __future__ import annotations

POLY = 0x1D

LKAS_ID = 0x169
STEER_TORQUE_SENSOR_ID = 0x185
MAX_TORQUE_NM = 1.0    # opendbc safety hard cap (MAX_TORQUE raw 100 = 1.00 Nm)
MAX_ABS_ANGLE_DEG = 600.0  # opendbc NISSAN_STEERING_LIMITS.max_angle

LKAS_STATUS_NAMES = {5: "INACTIVE", 6: "ACTIVE", 9: "FAULT"}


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
    if not 0.0 <= max_torque_nm <= MAX_TORQUE_NM:
        raise ValueError(
            f"max_torque {max_torque_nm} Nm is outside 0..{MAX_TORQUE_NM} Nm "
            "(opendbc nissan.h hard cap)"
        )
    if abs(angle_deg) > MAX_ABS_ANGLE_DEG:
        raise ValueError(
            f"angle {angle_deg} deg is outside +/-{MAX_ABS_ANGLE_DEG} deg "
            "(opendbc NISSAN_STEERING_LIMITS.max_angle)"
        )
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


def decode_lkas(frame: bytes) -> dict:
    """Decode a 0x169 LKAS-family frame (fields + checksum check)."""
    b = bytes(frame)
    raw = int.from_bytes(b[0:3], "big") >> 6
    return {
        "desired_angle_deg": raw * -0.01 + 1310.0,
        "desired_angle_raw": raw,
        "set_0x80_2": b[3],
        "max_torque_nm": b[4] * 0.01,
        "set_0x80": b[5],
        "lka_active": bool(b[6] & 0x10),
        "counter": b[6] & 0x0F,
        "checksum": b[7],
        "checksum_ok": nissan_checksum(b[:7]) == b[7],
    }


def decode_steer_status(frame: bytes) -> dict:
    """Decode a 0x185 STEER_TORQUE_SENSOR frame per the Nissan DBC."""
    b = bytes(frame)
    raw_angle = ((b[2] << 10) | (b[3] << 2) | (b[4] >> 6)) & 0x3FFFF
    raw_driver = (b[0] << 4) | (b[1] >> 4)
    status = (b[6] >> 4) & 0x0F
    return {
        "steer_angle_deg": raw_angle * -0.01 + 1310.0,
        "driver_torque_nm": raw_driver * -0.01 + 20.47,
        "lkas_torque_raw": b[5],
        "lkas_active": bool(b[4] & 0x20),
        "counter": b[6] & 0x0F,
        "lkas_status": status,
        "lkas_status_name": LKAS_STATUS_NAMES.get(status, "UNKNOWN"),
        "checksum": b[7],
        "crc8_j1850_match": nissan_checksum(b[:7]) == b[7],
    }


def looks_like_lkas(data: bytes) -> bool:
    """Heuristic: does this 8-byte frame match the Nissan 0x169 LKAS shape?

    Used by `analyze` to find an idle/HB LKAS-shaped frame on an unknown bus.
    """
    b = bytes(data)
    if len(b) != 8 or b[3] != 0x80 or b[5] != 0x80:
        return False
    if nissan_checksum(b[:7]) != b[7]:
        return False
    angle = parse_angle(b)
    return abs(angle) <= 100.0


if __name__ == "__main__":
    for deg, c in [(0.0, 0), (5.0, 1), (-5.0, 2)]:
        f = build_lkas(deg, c, lka_active=True, max_torque_nm=0.5)
        print(f"deg={deg:+5.1f} cnt={c} -> {f.hex(' ')}  roundtrip={parse_angle(f):+.2f} crc_ok={nissan_checksum(f[:7]) == f[7]}")
