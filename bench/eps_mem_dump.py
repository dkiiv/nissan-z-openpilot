#!/usr/bin/env python3
"""Read-only 0x23 dump of the EPS 128 KB readable window (0x00000000-0x0001FFFF).

Default session only — no programming session, no security, no writes.
Paced requests (20 ms) to stay gentle on the bus.
"""
import hashlib
import sys
import time

sys.path.insert(0, '.')
from zbench.bus import open_bus
from zbench.uds import isotp_request, format_uds

TX, RX = 0x743, 0x763
BASE = 0x00000000
SIZE = 0x20000
CHUNK = 128
OUT = 'logs/eps_mem_0x00000000_128k.bin'

bus = open_bus('panda', 0, 500000)
try:
    # make sure we are in default session; no session change beyond 10 01
    print("10 01 ->", format_uds(isotp_request(bus, TX, RX, bytes([0x10, 0x01]), timeout=1.0)))
    isotp_request(bus, TX, RX, bytes([0x3E, 0x00]), timeout=0.5)

    out = bytearray()
    errors = 0
    t0 = time.time()
    for off in range(0, SIZE, CHUNK):
        addr = BASE + off
        payload = bytes([0x23, 0x14]) + addr.to_bytes(4, 'big') + bytes([CHUNK])
        resp = None
        for attempt in range(2):
            resp = isotp_request(bus, TX, RX, payload, timeout=1.5)
            if resp and resp[0] == 0x63:
                break
            time.sleep(0.05)
        if not resp or resp[0] != 0x63:
            print(f"ERROR at 0x{addr:08X}: {format_uds(resp)}")
            errors += 1
            out.extend(b'\x00' * CHUNK)
        else:
            data = resp[1:]  # strip 0x63 — response payload is SID + data bytes (no ALFID)
            if len(data) < CHUNK:
                # pad short read with FF, record
                print(f"SHORT at 0x{addr:08X}: got {len(data)} bytes")
                data = data + b'\xff' * (CHUNK - len(data))
            out.extend(data[:CHUNK])
        time.sleep(0.02)
        if (off // CHUNK) % 128 == 0:
            print(f"  {off:6d}/{SIZE} ({100*off/SIZE:5.1f}%) elapsed {time.time()-t0:.1f}s")
    with open(OUT, 'wb') as f:
        f.write(out)
    print(f"wrote {OUT}: {len(out)} bytes, errors={errors}, elapsed={time.time()-t0:.1f}s")
    print("sha256:", hashlib.sha256(out).hexdigest())
finally:
    bus.shutdown()
