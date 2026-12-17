# zbench — Nissan Z (RZ34) EPS bench toolkit

Built for a Z EPS rack plus a **CANable (`gs_usb`)** or a **comma.ai grey panda**.
The workflow it supports: **capture a real car CAN log → analyze it → replay those exact signals while
injecting the Nissan 0x169 LKAS steer frame → watch the 0x185 status frame**; or stream steering live
from an Xbox controller with the `drive` command.

## Run on Windows

```powershell
cd C:\Users\khonsu\Downloads\nissan-z-openpilot\bench
.\zbench.cmd info
.\zbench.cmd panda-test --yes          # grey panda self-test (loopback, 0x7FF test frame)
.\zbench.cmd gamepad-test              # show controller axes/buttons (no CAN)
.\zbench.cmd monitor --interface panda
.\zbench.cmd capture --interface panda --out logs\z_vehicle_can.log --duration 60
.\zbench.cmd analyze logs\z_vehicle_can.log
.\zbench.cmd drive --interface panda --yes        # Xbox controller drives the 0x169 LKAS frames
.\zbench.cmd replay logs\z_real_car.log --angle 5 --torque 0.2 --yes --rx-out logs\z_replay_rx.log
```

`zbench.cmd` creates a private venv at `%LOCALAPPDATA%\zbench-venv` on first run and installs
`python-can`, `gs_usb`, `pyusb`, `libusb-package`, and `pygame` (needs internet once). Existing venvs are
checked and missing packages are added.

Linux/WSL (SocketCAN or virtual): `~/.venvs/can/bin/python bench/zbench.py <cmd> ...`

## Adapters

### CANable (gs_usb) — Windows default

`.\zbench.cmd monitor` uses `--interface gs_usb --channel 0` by default on Windows. The CANable must have
the WinUSB driver (Zadig) and its 120 Ω terminator **off** on a live car bus.

### Grey panda / comma panda (`--interface panda`)

`zbench` talks to the panda directly over USB (pyusb/libusb) — **no openpilot, panda Python package, or
safety stack is used**. Both panda CAN packet formats are supported and auto-detected from firmware:
legacy fixed 16-byte packets (openpilot ≤ 0.7.10) and v4 variable-length packets (last firmware that
built for STM32F4 grey/white/black pandas).

- Plug the grey panda's OBD-II connector directly into the **Z1 25+ Z Tuning Harness** secondary OBD-II
  port (or the bench OBD socket). It uses CAN bus 0 / OBD pins 6 & 14; override with `--channel 1` or `2`
  if your firmware maps a different bus.
- Windows: install the **WinUSB** driver for the panda with Zadig if Windows does not see it (same as
  the CANable). `.\zbench.cmd info` lists `panda_devices` and `gs_usb_devices`.
- TX requires **SAFETY_ALLOUTPUT** (panda debug/non-release firmware). If the panda is running release
  firmware it refuses that mode (RX only); `panda-test` and `drive`/`replay` report this explicitly.
  Monitoring/capture work in any mode. The grey panda is deprecated by comma.ai (last openpilot support
  0.7.10); `bench/zbench/panda.py` implements the wire protocol itself so old firmware still works for
  RX and, where allOutput is enabled, TX.
- `.\zbench.cmd panda-test --yes` probes the device, prints firmware/type/protocol/health, enables CAN
  loopback, sends one log-free `0x7FF` frame (`DE AD BE EF`), checks the echo, then restores `SILENT`.

### Z1 harness OBD-II pinout (CANable)

Z1 25+ Z Tuning Harness (SKU **Z1-83905**) ends in a secondary OBD-II socket. For the CANable use a
standard OBD-II **male** pigtail: **pin 6 = CAN-H, pin 14 = CAN-L, pin 4/5 = GND**; leave the CANable
120 Ω terminator off. The grey panda plugs straight in.

## Commands

| command | what it does |
|---|---|
| `info` | platform, python-can version, CANable/gs_usb detection, panda USB scan, pygame/gamepads |
| `loopback` | gs_usb adapter self-test: send a 0x7FF test frame in loopback mode and verify the echo |
| `panda-test` | grey/comma panda self-test: firmware/type/protocol, safety mode, CAN loopback echo |
| `gamepad-test` | list gamepads and stream live axes/buttons (no CAN traffic) |
| `monitor` | live read-only ID / count / Hz / last data view (sends nothing) |
| `capture --out FILE` | record to candump `.log` (+ `.meta.json`); default `bench/logs/z_eps_<time>.log` |
| `analyze FILE` | ID/period/jitter table, decode known Nissan IDs, scan for 0x169-shaped frames (even on a non-0x169 ID) |
| `drive` | **gamepad proof of concept**: stream 0x169 LKAS steering from the controller; optional `--replay FILE` baseline |
| `replay FILE [--angle DEG ...]` | replay logged frames at their original relative timestamps; optionally inject the 0x169 LKAS ramp in parallel |
| `inject --angle DEG` | send the LKAS ramp with no log replay (e.g. when the rack already has traffic) |
| `baseline [--angle DEG]` | send **synthetic Nissan-family** Vehicle-CAN traffic (Leaf 2018 + X-Trail 2017 + common DBC frames, speed default 60 kph, 0x002 angle follows the LKAS ramp) — the "bogus data" guess before a real Z log |
| `rehearse` | one-command rack bring-up: listen-only → UDS probe (+sweep) → baseline + neutral 0x169 → 3°/0.2 Nm LKAS ramp on top of baseline → DTC read; writes logs + `report.json`/`report.txt` under `bench/logs/rehearse_<time>/` |
| `uds` | ISO-TP UDS probe: TesterPresent, 10 01 / 10 03, DIDs F187/F190/F18A/F195, 19 02 DTCs; `--sweep 740-750` |

### drive (Xbox controller proof of concept)

Run on the PC with the Xbox Series X controller connected. Defaults:

- **Left stick X** (axis 0) → target angle, full stick = `--max-angle` (default 30°)
- **Hold LB** (button 4) = deadman / enable; **release LB = immediate neutral** on the next 10 ms tick
- **B** (button 1) quits; Ctrl-C also quits and sends 3 neutral frames
- Command angle slews at `--rate` deg/s (default 10, hard cap 20); `--torque` default 0.3 Nm (hard cap
  1.0); deadzone 0.08; `--invert` flips direction
- Steering ID is 0x169 at 100 Hz; `0x185` status is decoded live and printed ~4×/s
- `--replay FILE --loop` optionally replays a baseline log under the live steering (for a bench rack);
  any logged 0x169 frames are suppressed so only the gamepad sender is on that ID
- `--rx-out FILE` records all received frames (e.g. to see whether the EPS answers)
- `gamepad-test` shows the raw axis/button numbers if your controller maps buttons differently
  (use `--axis`, `--deadman-button`, `--quit-button` to remap).

### replay / inject steering profile

`--angle DEG` enables injection. Default profile: delay 0.5 s → ramp at 5 deg/s (min 0.5 s) → hold 3 s →
ramp back over the same time → neutral. Override with `--torque` (Nm, default 0.2), `--ramp`, `--hold`,
`--release`, `--delay`, `--steer-id` (hex, default 169), `--steer-hz` (default 100).

- `0x169` layout = opendbc Nissan DBC (`nissan_common.dbc` BO_ 361): 18-bit BE `DESIRED_ANGLE`
  (`raw=(1310-deg)*100` in bytes 0-2 top bits), byte3 `0x80`, byte4 `MAX_TORQUE` 0.01 Nm/LSB, byte5 `0x80`,
  byte6 counter low nibble + bit4 `LKA_ACTIVE`, byte7 CRC-8/J1850 (init 0, xorout 0xFF over bytes 0-6).
- Counters run 0-15 continuously; CRC recomputed every frame.
- While injecting, logged frames on the steer ID are suppressed by default (no two-sender counter mixing).
  Use `--keep-logged-steer` to disable, `--drop-id 0xNNN` to drop other IDs.
- `0x185` STEER_TORQUE_SENSOR frames received during a run are decoded live:
  angle, driver torque, LKAS torque, LKAS_ACTIVE, LKAS_STATUS (5=INACTIVE, 6=ACTIVE, 9=FAULT), counter.
  `--rx-out FILE` records all received frames; `--status-id` decodes a different ID with the same layout.

### Log formats accepted

- candump log: `(epoch) can0 169#7FEE0080008010F9` or `(epoch) can0 169 [8] 7F EE ...`
- Vector ASC (`... 169 Rx d 8 7F EE ...`)
- CSV: simple `timestamp,id,data` or SavvyCAN `Time Stamp,ID,Extended,Dir,Bus,LEN,D1..D8`

### Safety guards

- `MAX_TORQUE` hard-capped at 1.0 Nm (opendbc `nissan.h` limit); angle within ±600 deg; ramp rate ≤ 20 deg/s
  (default 5 deg/s, matching openpilot's low-speed Nissan angle-rate limit); no step inputs.
- `drive` requires a held deadman button; releasing it sends neutral immediately; quitting sends 3 neutral
  LKAS frames (0 deg / 0 Nm / LKA_ACTIVE=0) on exit/Ctrl-C.
- Interactive confirmation before transmitting on a real interface (`--yes` to skip; `virtual` never prompts).
- Always sends 3 neutral LKAS frames on exit/Ctrl-C if it transmitted.
- Does not send anything in `monitor` / `capture` / `analyze`.

## Bench wiring reminder (from ESM WD / `BENCH_PLAN.md`)

EPS connector E201 (Y02FB-1V): pin 1 CAN-L, pin 2 CAN-H, pin 3 IGN, pin 7 12 V batt, pin 8 GND.
Feed 12 V / 60-80 A with a current-limited supply, clamp the rack, fit **120 Ω termination on the bench
bus** (only the bench — never add a terminator to a live car bus), hands clear of the rack.

Success signal: with a real car log replaying, `0x185` flips to `LKAS_STATUS=6 (ACTIVE)` / `LKAS_ACTIVE=1`
and `STEER_ANGLE` follows the commanded ramp (rack moves with wheels off the ground / clamped).
If nothing happens: read DTCs with `zbench.cmd uds --yes` (C1602 NO TUNING SET, C1609 CAN VHCL SPEED,
U1000), check the log contains the EPS enable inputs (engine status, EPS assist request, drive mode,
vehicle speed, steering angle), and try `--steer-id` if the Z uses a different command ID.

## Before the real log: synthetic "bogus" Nissan-family traffic

`zbench baseline` / `zbench rehearse` build a guess from the openpilot/opendbc Nissan Leaf 2018 +
X-Trail 2017 + common DBCs (0x285/0x284/0x29a wheel speeds at 60 kph, 0x002 steering-angle sensor
following the steer ramp, 0x15c gas, 0x239/0x20b cruise buttons, 0x421/0x41f gearbox, 0x02a seatbelt,
0x354/0x299 ESP, 0x358/0x453 lights, 0x60d/0x454 doors, 0x1b6 ProPilot, 0x30f cruise state, 0x2b1
accel) and inject 0x169 LKAS frames on top. It does **not** include Z-specific engine-status / EPS-assist-
request frames (unknown IDs) and does not send 0x185/0x169 as baseline traffic. Treat it as a first
probe: if the EPS ignores it, that is expected on a new platform; the UDS DIDs/DTCs and 0x185 status
frames tell you what is missing. `rehearse` is the sequence to run once the rack is powered and wired.

## Getting a real Vehicle CAN log with CONSULT-III plus?

**No — CONSULT-III plus cannot export a raw CAN frame log.** Per Nissan's CONSULT-III plus manual:
- **Data Monitor** records selected ECU signal values at a chosen sampling rate (stored as `.dm`, exportable
  as `Flying Graph(*.txt)` signal-value tables) — decoded items, not CAN IDs/frames.
- **CAN Diag Support Monitor** shows CAN communication status viewed from a selected ECU and can save/print
  that diagnosis result — status, not a bus trace.
- **VDR** records the same kind of Data Monitor items inside the VI.

None of those contain the raw frame IDs/bytes/counters/checksums that `zbench replay` needs. For a raw
Vehicle CAN capture on a 2026 Z, the Z1 25+ Nissan Z Tuning Harness (Z1-83905, behind glove box at the
TPMS module connector) gives OBD-II access to Vehicle CAN — plug the grey panda or CANable there and run
`zbench capture`. The M109 gateway inline tap (pins 9/10) is the fallback but needs instrument-panel
removal. CONSULT Data Monitor is still useful for logging EPS signal names (ASSIST LEVEL %, steering
angle, engine status) to compare against a raw capture.

## Tests

```bash
python -m unittest discover -s bench/tests -v   # 41 tests, all on python-can virtual bus (no hardware)
```

Covers LKAS layout/CRC vs an independent CRC-8/J1850 implementation, 0x185 decode, candump/ASC/CSV
parsers, steer profile math/limits, timed replay on a virtual bus (counts, counters, suppression,
timing, RX logging), UDS multi-frame ISO-TP reassembly against a mock ECU, panda legacy/v4 packet
codec, deadman/slew/deadzone steering-controller logic, and gamepad `drive` on a virtual bus.
`bench/sample_synthetic.log` is a 1 s synthetic vehicle-CAN log for dry-run / virtual checks.
