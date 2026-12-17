# Bench plan — Nissan Z (RZ34) EPS rack

Goal: answer, safely and repeatably: **does the Z's EPS accept a steer-command frame, and what does it
need first?** Everything here comes from the 2023–2026 Z ESM (`docs/esm/FINDINGS.md`).

## BOM
1. **Used complete steering gear assembly** — part **49004-6GP4A** (supersedes 49004-6GP3A), non-Nismo.
   The ESM: *"The power steering control module is an integral part of the steering gear and linkage."*
   So the rack must come with its EPS motor + control module attached. Ask the salvage seller to cut the
   module's harness **connector with 6–12" of pigtail** (connector E201). Sources: car-part.com
   ("Steering Gear/Rack & Pinion", 2023–2025 Nissan Z), eBay, LKQ. Redline Auto Parts already sold a
   2024 Z EPS motor alone for $299.99 (motor only — not enough; the module lives on the gear). Budget
   ~$300–800.
2. Optional: steering angle sensor (column) / front camera module — not needed for the first test; buy
   later only if the bus sniff says the EPS needs STRG traffic it won't synthesize.
3. **12 V supply, 60–80 A** (car battery + charger OK). Clamp the rack to a bench frame; hands clear.
4. **CAN interface** — any CAN transceiver (this car section is classic CAN; a CAN-FD-capable adapter like
   CANable 2.0 FD / PCAN-USB FD / comma panda covers everything) + 120 Ω termination.
5. Wiring to EPS module connector **E201 (Y02FB-1V)**:
   | pin | signal | wire color |
   |---|---|---|
   | 1 | CAN-L | P |
   | 2 | CAN-H | L |
   | 3 | IGNITION POWER SUPPLY | R |
   | 7 | 12V BATTERY POWER SUPPLY | W |
   | 8 | GROUND | B |
   (Verify the connector id in `docs/esm/2025Z/sie/images/WD_pdf/jtgwa6096gb.pdf` visually.)

## Order of operations
0. **Read-only first.** Power it, *listen only*, map IDs and periods. Nothing sent.
1. **UDS discovery** (python-can + can-isotp + udsoncan): probe request 0x742 → response 0x762, then sweep
   around (0x740–0x750 with resp = req+0x20) for `0x10 0x01`/`0x10 0x03` response; read DIDs
   (`0xF187` part number, `0xF190` VIN, …). Record what the EPS's "vehicle specification (part number)"
   is. The ESM names the module **"EPS/DAST 3"**.
2. **Emulate the minimum car** the ESM says the EPS reads via CAN:
   - ECM: **engine status signal**, **EPS assist request signal** (prime suspect for an enable precondition)
   - BCM: drive mode signal
   - ABS: vehicle speed signal
   - steering angle sensor (STRG): steering angle signal
   IDs unknown for the Z → derive them from the listen log; the known Nissan DBC (Leaf/Altima) is the
   starting dictionary (0x285 wheel speeds, 0x30f cruise state, 0x15c/0x239 gas, 0x454/0x1cc brake).
   Watch DTCs: **C1609 CAN VHCL SPEED**, U1000 CAN COMM CIRCUIT, C1143 ST ANG SEN CIRCUIT,
   **C1602-01 NO TUNING SET** (means module info/config mismatch), C1604 torque sensor, C1606 EPS motor.
3. **Inject the Nissan LKAS frame** (`lkas_frame.py`): 0x169 layout — DESIRED_ANGLE 18-bit BE
   (`raw = (1310 − deg)·100`, in bits 23..6 of bytes 0–2), byte 3 = 0x80, byte 4 MAX_TORQUE
   (0.01 Nm/LSB, start at 0.2 Nm), byte 5 = 0x80, byte 6 = counter (low nibble) | 0x10 LKA_ACTIVE,
   byte 7 = CRC-8/J1850 (poly 0x1D, init 0x00, xorout 0xFF over bytes 0–6). Ramp tiny, 100 Hz.
   - The Z-specific IDs may differ — try 0x169 first, then try the discovered steer-cmd candidate.
4. **Watch status**: 0x185 STEER_TORQUE_SENSOR on the older DBC (STEER_ANGLE, STEER_TORQUE_LKAS,
   LKAS_STATUS, LKAS_ACTIVE) or whatever the Z uses. Success = rack pulls + status reflects LKAS.
5. **If it refuses / faults**: that's the "needs something" branch — likely missing enable signal
   (EPS assist request / engine status) or missing vehicle traffic; work through the DTC list in step 2.
   A part-number/config issue would show as C1602-01 (NO TUNING SET).

## Scripts
- **`bench/zbench.py` (+ `bench/zbench.cmd`, `bench/README.md`) — use this.** Bench toolkit:
  `monitor`, `capture` (candump log + meta), `analyze` (ID map, known-Nissan decode, 0x169-shape scan),
  `replay` (logged frames at original timing + parallel 0x169 LKAS ramp, suppresses logged steer ID,
  live 0x185 status decode, `--rx-out`), `inject`, `baseline` (synthetic Nissan-family "bogus" traffic +
  optional LKAS ramp), `rehearse` (one-command listen → UDS → baseline → LKAS ramp → DTCs report),
  `uds` (ISO-TP probe/sweep 0x742→0x762), `loopback`, `info`.
  On Windows `bench\zbench.cmd ...` auto-creates a venv and talks to the CANable as gs_usb/WinUSB.
  Log inputs: candump, Vector ASC, CSV (simple/SavvyCAN).
- `lkas_frame.py` — standalone 0x169 frame builder + 0x185 status decoder (checksum cross-checked against
  opendbc's `nissan_checksum`; torque ≤ 1.0 Nm and angle ±600° bounds enforced).
- `can_bench.py` — legacy minimal SocketCAN helper (`listen` / `inject-lkas`); superseded by zbench.py.
- `sample_synthetic.log` — synthetic 1 s log for dry-run / virtual-bus checks.
- Tests: `python -m unittest discover -s bench/tests -v` (virtual CAN, no hardware).
  Deps (zbench.cmd installs them): `python-can`, `gs_usb`, `pyusb`, `libusb-package`.
