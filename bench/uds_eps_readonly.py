#!/usr/bin/env python3
"""Read-only UDS capability probe for the Z EPS (0x743 -> 0x763).

No writes, no security-key attempts, no routines: only session control,
ReadDataByIdentifier, ReadDTCInformation, SecurityAccess request-seed,
ReadMemoryByAddress, RequestUpload.
"""
import sys
sys.path.insert(0, '.')
from zbench.bus import open_bus
from zbench.uds import isotp_request, format_uds

TX, RX = 0x743, 0x763
bus = open_bus('panda', 0, 500000)
try:
    def req(payload, timeout=1.0):
        r = isotp_request(bus, TX, RX, bytes(payload), timeout=timeout)
        print(f"  {bytes(payload).hex(' ').upper():32s} -> {format_uds(r)}")
        return r

    print("== TesterPresent / sessions ==")
    req([0x3E, 0x00])
    req([0x10, 0x01])
    req([0x10, 0x03])
    req([0x10, 0x02], timeout=1.5)
    req([0x3E, 0x00])
    req([0x10, 0x01])

    print("\n== Identity / version DIDs ==")
    for did in (0xF186, 0xF187, 0xF188, 0xF18A, 0xF18C, 0xF190, 0xF191, 0xF192, 0xF195, 0xF196, 0xF197, 0xF198, 0xF199):
        req([0x22, did >> 8, did & 0xFF])

    print("\n== ReadDTCInformation (read-only) ==")
    req([0x19, 0x01])        # reportNumberOfDTCByStatusMask? needs mask; try 0x19 0x01 0xFF
    req([0x19, 0x01, 0xFF])
    req([0x19, 0x02, 0xFF])  # readDTCByStatusMask
    req([0x19, 0x0A])        # supported DTCs
    req([0x19, 0x0A, 0xFF])

    print("\n== SecurityAccess: request seed only (no key sent) ==")
    req([0x27, 0x01])
    req([0x27, 0x03])

    print("\n== Memory read / upload capability (expect denial if locked) ==")
    req([0x23, 0x14, 0x00, 0x00, 0x00, 0x00, 0x04])              # read 4 bytes @ 0x00000000
    req([0x23, 0x14, 0x08, 0x00, 0x00, 0x00, 0x04])              # read 4 bytes @ 0x08000000
    req([0x35, 0x00, 0x44, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x10])  # request upload 16 bytes
finally:
    bus.shutdown()
