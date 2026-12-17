# zbench — Nissan Z (RZ34) EPS bench toolkit

Built for the benched Z EPS rack + CANable (`gs_usb`, VID:PID `1d50:606f`).
The workflow it supports: **capture a real car CAN log → analyze it → replay those exact signals to the
rack while injecting the Nissan 0x169 LKAS steer frame → watch the 0x185 status frame**.

## Run on Windows (CANable on WinUSB)

```powershell
cd C:\Users\khonsu\Downloads\nissan-z-openpilot\bench
.\zbench.cmd info
.\zbench.cmd monitor
.\zbench.cmd capture --out logs\z_bench_idle.log --duration 30
.\zbench.cmd analyze logs\z_bench_idle.log
.\zbench.cmd uds --yes
.\zbench.cmd replay logs\z_real_car.log --angle 5 --torque 0.2 --yes --rx-out logs\z_replay_rx.log
```

`zbench.cmd` creates a private venv at `%LOCALAPPDATA%\zbench-venv` on first run and installs
`python-can`, `gs_usb`, `pyusb`, `libusb-package` (needs internet once). `zbench.py` also works with
any Python that has python-can + gs_usb + pyusb + libusb_package installed.

Linux/WSL (SocketCAN or virtual): `~/.venvs/can/bin/python bench/zbench.py <cmd> ...`

## Commands

| command | what it does |
|---|---|
| `info` | platform, python-can version, CANable/libusb detection |
| `loopback` | gs_usb adapter self-test: send a 0x7FF test frame in loopback mode and verify the echo (harmless, no LKAS frame) |
| `monitor` | live read-only ID / count / Hz / last data view (sends nothing) |
| `capture --out FILE` | record to candump `.log` (+ `.meta.json`); default `bench/logs/z_eps_<time>.log` |
| `analyze FILE` | ID/period/jitter table, decode known Nissan IDs, scan for 0x169-shaped frames (even on a non-0x169 ID) |
| `replay FILE [--angle DEG ...]` | replay logged frames at their original relative timestamps; optionally inject the 0x169 LKAS ramp in parallel |
| `inject --angle DEG` | send the LKAS ramp with no log replay (e.g. when the rack already has traffic) |
| `uds` | ISO-TP UDS probe: TesterPresent, 10 01 / 10 03, DIDs F187/F190/F18A/F195, 19 02 DTCs; `--sweep 740-750` |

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
- Interactive confirmation before transmitting on a real interface (`--yes` to skip; `virtual` never prompts).
- Always sends 3 neutral LKAS frames (0 deg / 0 Nm / LKA_ACTIVE=0) on exit/Ctrl-C if it transmitted.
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

## Tests

```bash
python -m unittest discover -s bench/tests -v   # 20 tests, all on python-can virtual bus (no hardware)
```

Covers LKAS layout/CRC vs an independent CRC-8/J1850 implementation, 0x185 decode, candump/ASC/CSV
parsers, steer profile math/limits, timed replay on a virtual bus (counts, counters, suppression,
timing, RX logging), and UDS multi-frame ISO-TP reassembly against a mock ECU.
`bench/sample_synthetic.log` is a 1 s synthetic vehicle-CAN log for dry-run / virtual checks.
