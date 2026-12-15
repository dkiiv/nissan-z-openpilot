#!/usr/bin/env python3
"""Bench helper for the Nissan Z (RZ34) EPS rack.

Modes:
  listen        map CAN IDs: counts, period, last 8 bytes (read-only, run first)
  inject-lkas   send the Nissan 0x169 LKAS frame at 100 Hz with a tiny angle ramp;
                prints any change on status IDs (e.g. 0x185) while injecting
Deps: python-can (pip install python-can)

Examples:
  python can_bench.py listen --interface socketcan --channel can0
  python can_bench.py inject-lkas --interface socketcan --channel can0 --angle 5 --max-torque 0.2
"""
import argparse
import math
import sys
import time
import collections

try:
    import can
except ImportError:
    sys.exit("python-can is required: pip install python-can")

from lkas_frame import build_lkas

LKAS_ID = 0x169
STATUS_IDS = (0x185, 0x002)  # older Nissan DBC: STEER_TORQUE_SENSOR / angle frame


def listen(channel, interface, duration):
    bus = can.Bus(channel=channel, interface=interface)
    stats = {}  # id -> [count, first_ts, last_ts, last_data]
    t0 = time.time()
    print(f"listening on {channel} for {duration}s ...")
    try:
        while time.time() - t0 < duration:
            msg = bus.recv(timeout=0.5)
            if msg is None:
                continue
            st = stats.setdefault(msg.arbitration_id, [0, msg.timestamp, msg.timestamp, b""])
            st[0] += 1
            st[1] = st[1] if st[0] > 1 else msg.timestamp
            st[2] = msg.timestamp
            st[3] = bytes(msg.data)
    finally:
        bus.shutdown()
    print(f"\n{'ID':>6} {'n':>7} {'period ms':>10}  last data")
    for cid in sorted(stats):
        n, t_first, t_last, data = stats[cid]
        period = (t_last - t_first) / (n - 1) * 1000 if n > 1 else float("nan")
        print(f"0x{cid:03X} {n:7d} {period:10.1f}  {data.hex(' ')}")


def inject_lkas(channel, interface, angle, max_torque, hz, ramp_s):
    bus = can.Bus(channel=channel, interface=interface)
    period = 1.0 / hz
    frame_no = 0
    last_status = {}
    status_cnt = collections.Counter()
    print(f"injecting 0x{LKAS_ID:X} @ {hz} Hz, target angle {angle} deg, max torque {max_torque} Nm")
    print("Ctrl-C to stop.")
    t0 = time.time()
    next_tx = t0
    try:
        while True:
            now = time.time()
            t = now - t0
            ramp = min(1.0, t / ramp_s) if ramp_s > 0 else 1.0
            data = build_lkas(angle * ramp, frame_no % 16, lka_active=True, max_torque_nm=max_torque)
            bus.send(can.Message(arbitration_id=LKAS_ID, data=data, is_extended_id=False))
            frame_no += 1

            # drain inbound frames for the rest of this period
            next_tx += period
            while True:
                wait = next_tx - time.time()
                if wait <= 0:
                    break
                msg = bus.recv(timeout=min(wait, period))
                if msg is None:
                    break
                cid = msg.arbitration_id
                if cid in STATUS_IDS:
                    d = bytes(msg.data)
                    if last_status.get(cid) != d:
                        last_status[cid] = d
                        print(f"[{time.time()-t0:6.2f}s] 0x{cid:03X}: {d.hex(' ')}  (n={status_cnt[cid]})")
                    status_cnt[cid] += 1
            if next_tx < time.time() - 0.5:  # fell behind; resync
                next_tx = time.time()
    except KeyboardInterrupt:
        pass
    finally:
        bus.shutdown()
    print("status frame counts:", {hex(k): v for k, v in status_cnt.items()})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["listen", "inject-lkas"])
    ap.add_argument("--interface", default="socketcan")
    ap.add_argument("--channel", default="can0")
    ap.add_argument("--duration", type=float, default=10.0)
    ap.add_argument("--angle", type=float, default=5.0)
    ap.add_argument("--max-torque", type=float, default=0.2)
    ap.add_argument("--hz", type=float, default=100.0)
    ap.add_argument("--ramp", type=float, default=3.0)
    a = ap.parse_args()
    if a.mode == "listen":
        listen(a.channel, a.interface, a.duration)
    else:
        inject_lkas(a.channel, a.interface, a.angle, a.max_torque, a.hz, a.ramp)


if __name__ == "__main__":
    main()
