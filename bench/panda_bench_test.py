#!/usr/bin/env python3
"""Bench verification: grey panda, no CAN wiring attached.

1. identity + health
2. CAN loopback on bus 0 (safety allOutput, 500 kbps): send 0x7FF DE AD BE EF, expect echo
3. restore silent safety mode, exit loopback
"""
import time

from panda import Panda
from opendbc.car.structs import CarParams

with Panda(cli=False) as p:
    print("type:", p.get_type().hex(), "(02 = grey)")
    print("version:", p.get_version())
    print("packets:", p.get_packets_versions())
    print("mcu:", p.get_mcu_type())
    print("health:", p.health())

    print("\n-- loopback test, bus 0, 500 kbps --")
    p.set_can_speed_kbps(0, 500)
    p.set_safety_mode(CarParams.SafetyModel.allOutput)
    p.set_can_loopback(True)
    time.sleep(0.1)
    p.can_send(0x7FF, b"\xde\xad\xbe\xef\x00\x00\x00\x00", 0)
    echo = None
    for _ in range(20):
        try:
            got = p.can_recv()
        except Exception:
            time.sleep(0.05)
            continue
        if got:
            echo = got[0]
            break
        time.sleep(0.05)
    print("echo:", echo)
    ok = echo is not None and echo[0] == 0x7FF and bytes(echo[1]) == b"\xde\xad\xbe\xef\x00\x00\x00\x00"
    print("LOOPBACK:", "PASS" if ok else "FAIL")

    p.set_can_loopback(False)
    p.set_safety_mode(CarParams.SafetyModel.silent)
    print("restored: safety_mode =", p.health()["safety_mode"])
    print("final health safety_tx_blocked =", p.health()["safety_tx_blocked"])
