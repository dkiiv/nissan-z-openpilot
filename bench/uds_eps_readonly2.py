#!/usr/bin/env python3
"""Read-only UDS probe round 2: sessions+SecurityAccess seed, memory read map."""
import sys
sys.path.insert(0, '.')
from zbench.bus import open_bus
from zbench.uds import isotp_request, format_uds

TX, RX = 0x743, 0x763
bus = open_bus('panda', 0, 500000)
try:
    def req(payload, timeout=1.0, wait_extra=0.0):
        r = isotp_request(bus, TX, RX, bytes(payload), timeout=timeout)
        print(f"  {bytes(payload).hex(' ').upper():34s} -> {format_uds(r)}")
        if wait_extra:
            # drain delayed responses (e.g. 7F xx 78 response pending)
            for _ in range(3):
                d = isotp_request(bus, TX, RX, bytes([0x3E, 0x00]), timeout=wait_extra)
                print(f"  {'3E 00 (drain)':34s} -> {format_uds(d)}")
        return r

    print("== Sessions ==")
    req([0x10, 0x01])
    req([0x10, 0x03])
    print("  -- extended session: security seed request --")
    req([0x27, 0x01])
    req([0x27, 0x03])
    req([0x27, 0x11])

    print("\n== Programming session ==")
    r = isotp_request(bus, TX, RX, bytes([0x10, 0x02]), timeout=3.0)
    print(f"  {'10 02 (up to 3s)':34s} -> {format_uds(r)}")
    for _ in range(4):
        r = isotp_request(bus, TX, RX, bytes([0x3E, 0x00]), timeout=0.6)
        print(f"  {'3E 00':34s} -> {format_uds(r)}")
    print("  -- programming session: security seed request --")
    req([0x27, 0x01])
    req([0x27, 0x03])
    print("  -- back to default --")
    req([0x10, 0x01])

    print("\n== ReadMemoryByAddress probes (read-only; 4-byte addr, 1-byte size ALFID 0x14) ==")
    for addr, n in [
        (0x00000000, 4), (0x00000000, 16), (0x00000010, 16), (0x00000100, 16),
        (0x00001000, 16), (0x00010000, 16), (0x00080000, 16), (0x00100000, 16),
        (0x08000000, 16), (0x20000000, 16), (0xFFFFFFFF, 4),
    ]:
        payload = bytes([0x23, 0x14]) + addr.to_bytes(4, 'big') + bytes([n])
        resp = isotp_request(bus, TX, RX, payload, timeout=1.0)
        txt = format_uds(resp)
        print(f"  addr=0x{addr:08X} n={n:2d} -> {txt}")
finally:
    bus.shutdown()
