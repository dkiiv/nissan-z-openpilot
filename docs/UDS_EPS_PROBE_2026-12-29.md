# EPS UDS read-only capability probe — 2026-12-29

Module: Z EPS (0x743 → 0x763), part 248091YC0A, software `C53_REL_SEP/14/2023`.
Car running, Z1 harness, grey panda. Raw transcripts:
`bench/logs/uds_eps_readonly*.txt`, `uds_eps_memmap_2026-12-29.txt` (local-only).
No writes, no key attempts, no routines.

## Sessions

| Request | Response | Meaning |
|---|---|---|
| `10 01` | `50 01 00 32 01 F4` | default OK (P2=50 ms, P2*=5000 ms) |
| `10 03` | `50 03 00 32 01 F4` | extended OK |
| `10 02` | `7F 10 78` → `50 02 00 32 01 F4` | **programming session supported** (responds pending, ~1 s) |

## SecurityAccess (0x27)

| Session | Request | Response |
|---|---|---|
| default | `27 01` / `27 03` / `27 11` | `7F 27 7F` (service not supported in session) |
| extended | `27 01` / `27 03` / `27 11` | `7F 27 7F` |
| **programming (10 02)** | `27 01` | **`67 01` + 32-byte seed** (e.g. `D3 E0 37 66 … 70 09 A8`) |
| programming | `27 03` | `7F 27 12` (subFunction not supported) |

So level 0x01 is the only seed level, and only reachable from the programming
session. A **32-byte seed** points to a challenge-response scheme (likely a
signature/AES verification with a 128-byte key, as seen in other modern
ECUs), not a simple seed→key transform. No key was sent.

## ReadDataByIdentifier

| DID | Value |
|---|---|
| F187 | `248091YC0A` (part number) |
| F188 | `248091YC0A` |
| F18A | `2L17` |
| F18C | `0068752219` (serial-ish) |
| F190 | all zeros (VIN not stored) |
| F191 | `0000026097` |
| F195 | `C53_REL_SEP/14/2023` |
| F186/F192/F196–F199 | no response / `7F 22 31` |

## ReadDTCInformation

- `19 01 FF` → `59 01 09 00 00 00` (9 DTCs available, status mask 0x09)
- `19 02 FF` → `59 02 09` (no stored DTC records)
- `19 0A` → 40-byte supported-DTC list (`59 0A 09` + records: A22345, A20529,
  A20587, … A20F23)

## ReadMemoryByAddress (0x23) — **open without security**

Request format `23 14 <addr:4 BE> <len:1>`. Works in default session with no
unlock:

- **Valid window: `0x00000000`–`0x0001FFFF` (128 KB)** — 32 × 4 KB windows all
  answer `63 <data>`.
- `0x00020000` and above → `7F 23 31` (requestOutOfRange).
- Sample: `0x1000` = `2E 00 00 A6 00 00 00 48 17 …`; `0x10000` = `01 06 2D 02…`;
  most of the window is zeros/FF — looks like RAM/data/flash-adjacent, not an
  obvious code image (no vector table at 0x0).

## RequestUpload (0x35)

Not tested: request exceeds a single ISO-TP frame and zbench's UDS helper
only sends single-frame requests (would need ISO-TP multi-frame TX). Expected
to require the programming session + security anyway.
