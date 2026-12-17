"""Synthetic Nissan-family Vehicle-CAN traffic ("bogus data" baseline).

There is no Z-specific CAN log yet, so this sends the known Nissan-family
frames from the openpilot/opendbc Leaf 2018 and X-Trail 2017 DBCs (plus the
shared Nissan common frames) at typical rates, with a configurable vehicle
speed and a steering-angle-sensor frame (0x002) that follows the LKAS angle
profile. It is a guess/hypothesis only — the Z EPS may ignore IDs/layouts it
does not recognise; watch for 0x185 status frames and read DTCs.

References (opendbc):
  opendbc/dbc/generator/nissan/_nissan_common.dbc
  opendbc/dbc/generator/nissan/nissan_leaf_2018.dbc
  opendbc/dbc/generator/nissan/nissan_x_trail_2017.dbc
"""
from __future__ import annotations

import math
from typing import Optional

from lkas_frame import LKAS_ID, build_lkas
from .logs import LogFrame
from .replay import SteerProfile

# Signal periods (seconds). Chosen as typical Nissan-family cycle times.
PERIOD_FAST = 0.01   # 100 Hz: wheel speeds + steering angle sensor
PERIOD_GAS = 0.02    # 50 Hz
PERIOD_CRUISE = 0.05  # 20 Hz
PERIOD_SLOW = 0.10   # 10 Hz: body/gearbox/lights/cruise state


def _be16(value: float) -> bytes:
    v = max(0, min(65535, int(round(value))))
    return v.to_bytes(2, "big")


def _steer_angle_sensor_frame(angle_deg: float, counter: int) -> bytes:
    """0x002 STEER_ANGLE_SENSOR (5 bytes, common DBC).

    STEER_ANGLE 0|16@1- scale -0.1: physical = raw * -0.1 -> raw = -angle*10
    (signed little-endian). byte3 = SET_ME_X07 (0x07), byte4 low nibble = COUNTER.
    """
    raw = max(-32768, min(32767, int(round(-angle_deg * 10.0))))
    b = bytearray(5)
    b[0:2] = raw.to_bytes(2, "little", signed=True)
    b[2] = 0  # STEER_ANGLE_RATE
    b[3] = 0x07
    b[4] = counter & 0x0F
    return bytes(b)


def _wheel_frame(speed_kph: float) -> bytes:
    # 0x285 / 0x284 / 0x29a: two 16-bit BE wheel speeds, 0.005 kph/LSB.
    raw = round(max(0.0, speed_kph) / 0.005)
    return _be16(raw) + _be16(raw) + b"\x00\x00\x00\x00"


def _times(duration: float, period: float):
    n = int(math.ceil(duration / period))
    for i in range(n):
        t = i * period
        if t >= duration:
            break
        yield t


def synthetic_frames(duration: float, speed_kph: float = 60.0,
                     profile: Optional[SteerProfile] = None,
                     include_x_trail: bool = True) -> list[LogFrame]:
    """Build synthetic Nissan-family Vehicle-CAN frames for `duration` seconds."""
    if duration <= 0:
        return []
    frames: list[LogFrame] = []

    def add(t: float, arb_id: int, data: bytes) -> None:
        frames.append(LogFrame(t, arb_id, data))

    # Steering angle sensor (0x002) follows the LKAS angle profile, if any.
    counter = 0
    for t in _times(duration, PERIOD_FAST):
        angle = profile.state(t)[0] if profile is not None else 0.0
        add(t, 0x002, _steer_angle_sensor_frame(angle, counter))
        counter = (counter + 1) & 0x0F

    # Rear wheel speeds (common) + Leaf front (0x284) + X-Trail front (0x29a)
    wheel = _wheel_frame(speed_kph)
    for t in _times(duration, PERIOD_FAST):
        add(t, 0x285, wheel)
        add(t, 0x284, wheel)
        if include_x_trail:
            add(t, 0x29A, wheel)

    # Rough acceleration, 0 m/s^2 -> raw (0 - (-16.5)) / 0.0005 = 33000 = 0x80E8
    for t in _times(duration, PERIOD_GAS):
        add(t, 0x2B1, bytes([0x80, 0xE8, 0, 0, 0, 0, 0, 0]))

    # 0x30f CRUISE_STATE (3 bytes), CRUISE_ENABLED bit 3 of byte 0 = off
    for t in _times(duration, PERIOD_SLOW):
        add(t, 0x30F, bytes([0x00, 0x00, 0x00]))

    # Leaf 0x239 CRUISE_THROTTLE (8 bytes): gas 0, inverted 0xFF,
    # CRUISE_AVAILABLE bit17=0x02 (byte2), NO_BUTTON_PRESSED bit29=0x20 (byte3),
    # COUNTER bits 32..33 (byte4 low 2 bits).
    for i, t in enumerate(_times(duration, PERIOD_CRUISE)):
        b = bytearray(8)
        b[0] = 0x00          # GAS_PEDAL
        b[1] = 0xFF          # GAS_PEDAL_INVERTED
        b[2] = 0x02          # CRUISE_AVAILABLE
        b[3] = 0x20          # NO_BUTTON_PRESSED
        b[4] = i & 0x03      # COUNTER (2-bit)
        add(t, 0x239, bytes(b))

    # Leaf 0x1cc BRAKE_PEDAL, 0x280 CANCEL_MSG, 0x60d DOORS_LIGHTS
    for t in _times(duration, PERIOD_GAS):
        add(t, 0x1CC, bytes(8))
    for t in _times(duration, PERIOD_SLOW):
        add(t, 0x280, bytes(8))
        add(t, 0x60D, bytes(8))
        add(t, 0x355, bytes(8))  # HUD_SETTINGS (kph -> SPEED_MPH 0)
        add(t, 0x358, bytes(8))  # LIGHTS (blinkers off)
        add(t, 0x354, bytes(8))  # ESP (not disabled)
        add(t, 0x421, bytes([0x08, 0x00, 0x00]))  # GEARBOX: GEAR_SHIFTER=P(1)

    # Leaf 0x02a SEATBELT: driver latched bit27 -> byte3 bit3 = 0x08
    for t in _times(duration, PERIOD_SLOW):
        b = bytearray(8)
        b[3] = 0x08
        add(t, 0x02A, bytes(b))

    if include_x_trail:
        # X-Trail 0x15c GAS_PEDAL (8 bytes) at 50 Hz
        for t in _times(duration, PERIOD_GAS):
            add(t, 0x15C, bytes(8))
        # X-Trail 0x20b CRUISE_THROTTLE (6 bytes): NO_BUTTON_PRESSED bit13 ->
        # byte1 bit5 = 0x20; gas/brake 0.
        for t in _times(duration, PERIOD_CRUISE):
            b = bytearray(6)
            b[1] = 0x20
            add(t, 0x20B, bytes(b))
        # X-Trail 0x1b6 PRO_PILOT (8 bytes): cruise off, counter in byte6 high nibble
        for i, t in enumerate(_times(duration, PERIOD_SLOW)):
            b = bytearray(8)
            b[6] = (i & 0x0F) << 4  # COUNTER 55|4@0+
            add(t, 0x1B6, bytes(b))
        # X-Trail 0x299 ESP, 0x453 LIGHTS
        for t in _times(duration, PERIOD_SLOW):
            add(t, 0x299, bytes(8))
            add(t, 0x453, bytes(8))
        # X-Trail 0x41f GEARBOX (2 bytes): GEAR_SHIFTER P(1) -> byte0 0x08
        for t in _times(duration, PERIOD_SLOW):
            add(t, 0x41F, bytes([0x08, 0x00]))
        # X-Trail 0x454 DOORS_LIGHTS (8 bytes): doors closed bits 40,42,44,46 ->
        # byte5 = 0x55; open bits 0; brake light 0; user brake 0.
        for t in _times(duration, PERIOD_SLOW):
            b = bytearray(8)
            b[5] = 0x55
            add(t, 0x454, bytes(b))
        # X-Trail 0x4f9 HUD (7 bytes): seatbelt latched bit25 -> byte3 bit1 = 0x02
        for t in _times(duration, PERIOD_SLOW):
            b = bytearray(7)
            b[3] = 0x02
            add(t, 0x4F9, bytes(b))

    frames.sort(key=lambda f: f.t)
    return frames


def profile_test_frames(duration: float, profile: SteerProfile, speed_kph: float = 60.0) -> list[LogFrame]:
    """Convenience for tests: synthetic traffic whose 0x002 angle follows profile."""
    return synthetic_frames(duration, speed_kph=speed_kph, profile=profile)
