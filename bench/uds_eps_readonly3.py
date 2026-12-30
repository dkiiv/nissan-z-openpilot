#!/usr/bin/env python3
"""Read-only UDS memory map probe: which 4 KB windows answer 0x23."""
import sys
sys.path.insert(0, '.')
from zbench.bus import open_bus
from zbench.uds import isotp_request, format_uds

TX, RX = 0x743, 0x763
bus = open_bus('panda', 0, 500000)
try:
    isotp_request(bus, TX, RX, bytes([0x10, 0x01]), timeout=1.0)
    print("addr        n=8 response")
    valid = []
    for addr in range(0, 0x100000, 0x1000):
        payload = bytes([0x23, 0x14]) + addr.to_bytes(4, 'big') + bytes([8])
        resp = isotp_request(bus, TX, RX, payload, timeout=0.6)
        if resp and resp[0] == 0x63:
            valid.append(addr)
            data = resp[2:2 + 8].hex(' ').upper()
            print(f"0x{addr:08X}  {data}")
        elif resp and len(resp) >= 3 and resp[0] == 0x7F:
            txt = format_uds(resp)
        else:
            txt = format_uds(resp)
        if resp is None or resp[0] == 0x7F:
            print(f"0x{addr:08X}  {txt}")
    print(f"\nvalid windows: {len(valid)} -> {[hex(a) for a in valid]}")
    # look at the first 64 bytes of the mapped space
    payload = bytes([0x23, 0x14]) + (0).to_bytes(4, 'big') + bytes([64])
    resp = isotp_request(bus, TX, RX, payload, timeout=1.0)
    print("\nfirst 64 bytes @ 0x00000000:")
    if resp and resp[0] == 0x63:
        d = resp[2:]
        for i in range(0, len(d), 16):
            print(f"  {i:04X}: {d[i:i+16].hex(' ').upper()}")
    else:
        print(" ", format_uds(resp))
finally:
    bus.shutdown()
