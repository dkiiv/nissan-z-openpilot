#!/usr/bin/env python3
"""Listen-only Vehicle CAN capture via a (grey) panda — candump-format log.

Designed for the Nissan Z (2026) + Z1 gateway-bypass harness: panda plugged
into the harness's secondary OBD-II socket (pins 6/14 = Vehicle CAN-H/L),
power from USB. Bus 0 is the OBD port. Sends nothing except panda init
(safety mode silent, 500 kbps). Output is compatible with zbench `analyze`.

Run with a panda checkout (see bench/PANDA.md):
  cd ~/projects/panda && PYTHONPATH=. .venv/bin/python bench/panda_capture.py --duration 30 --out ~/z_capture.log
"""
import argparse
import time
from collections import Counter

from panda import Panda
from opendbc.car.structs import CarParams


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=float, default=30.0)
    ap.add_argument("--bus", type=int, default=0)
    ap.add_argument("--bitrate", type=int, default=500)
    ap.add_argument("--out", default=None, help="candump log path (default: stdout only)")
    a = ap.parse_args()

    with Panda(cli=False) as p:
        print(f"panda {p.get_usb_serial()} type={p.get_type().hex()} "
              f"version={p.get_version()} packets={p.get_packets_versions()}")
        p.set_can_speed_kbps(a.bus, a.bitrate)
        p.set_safety_mode(CarParams.SafetyModel.silent)

        counts: Counter[int] = Counter()
        n = 0
        t0 = time.monotonic()
        fh = open(a.out, "w") if a.out else None
        try:
            while time.monotonic() - t0 < a.duration:
                for addr, data, bus in p.can_recv():
                    if bus != a.bus:
                        continue
                    n += 1
                    counts[addr] += 1
                    if fh:
                        fh.write(f"({time.time():.6f}) can{a.bus} {addr:03X}#{bytes(data).hex()}\n")
        except KeyboardInterrupt:
            print("^C")
        finally:
            if fh:
                fh.close()
        print(f"captured {n} frames on bus {a.bus} in {time.monotonic() - t0:.1f}s, {len(counts)} distinct ids")
        for cid, c in counts.most_common(20):
            print(f"  0x{cid:03X}: {c}")
        if a.out:
            print(f"wrote {a.out}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
