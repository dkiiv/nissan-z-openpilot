# Research notes — Nissan Z (RZ34) direct-rack openpilot

## Dealer tooling (Nissan's ODIS)
- **CONSULT-III plus** (+ Nissan Vehicle Interface VI2/VI3) covers the Z. **CONSULT 4** does NOT cover the Z
  (C4 list: 2023+ Ariya, 2024+ Rogue, 2025+ Kicks/Murano/Pathfinder/Armada, 2026+ Sentra/Leaf).
- Coding function: **Re/programming, Configuration** — modes A save/write, B EPC-linked, **C manual
  (Type ID / system number / set value from ESM configuration list)**, D auto-config by VIN.
- Prices (as listed at time of research): TechInfo viewing 1d $35 / 30d $135 / 90d $390 / 1y $1,250;
  C-III plus software $1,950/yr; C-III plus + C4 $3,875/yr. C-III plus over generic J2534 exists in the
  Russian scene (patched builds).
- Nissan SGW (security gateway) blocks special functions/coding on some new models (Autel list 2023-11:
  X-Trail HT33, Note/Note Aura HE13, Sakura KE0 only; SGW unlock ~$18.80/24 h, JP/EU). Z not listed.
- Third-party: Autel added Nissan "Coding" (models ≤ H1 2023); G-scan CGW coding read/change + SGW annual
  contract; Carista supports RZ34 (47 features: customization = 20 BCM items; diagnostics include
  "Active steering (DAST3)" and "Lane-keeping assist" entries).

## Nissan config evidence for ADAS variants on steering modules
- 2014 Q50 DAST TSB (NHTSA SB-10054744): configuration written to EPS/DAST 3; part specs differ
  **with vs without Active Lane Control** → Nissan steering-module config can encode ADAS variant.
- 2023 Sentra HFM TSB NTB22-037: manual config by Type ID (285J7-6LE1B with RES / 6LE4B without).

## Z (RZ34) facts
- No ProPilot in any market (US brochure, JP spec pages); LDW warning-only; ICC full-speed follow 30–135 km/h.
- Rack 49004-6GP3A → 49004-6GP4A (list ~$2,630); gear 49200-6GP3A (~$1,064); used EPS motor ~$300 (Redline).
  JTEKT is Nissan's EPS supplier family (Altima rack 49001-6SA5A = JTEKT per recall 23V-882).
- 5ch RZ34 threads: no CAN/coding/ProPilot chatter. Minkara: ProPilot camera/ADAS ECU swaps fail unless
  part-number/system spec matches; used ADAS module swap can make cluster icons appear (Q50 threads).
- Carista diagnostic tree lists LKA module present on Z → camera-side ADAS module addressable.

## opendbc Nissan (upstream, checked 2026-12)
- Cars: NISSAN_XTRAIL, NISSAN_LEAF, NISSAN_LEAF_IC, NISSAN_ROGUE, NISSAN_ALTIMA. No Z.
- `SteerControlType.angle`; steer cmd msg **0x169 LKAS** (see README for layout);
  status **0x185 STEER_TORQUE_SENSOR** (STEER_ANGLE, STEER_TORQUE_DRIVER, STEER_TORQUE_LKAS, LKAS_STATUS,
  LKAS_ACTIVE). RX refs: 0x285 WHEEL_SPEEDS_REAR, 0x30f CRUISE_STATE, 0x15c/0x239 GAS_PEDAL, 0x454/0x1cc
  DOORS/BRAKE. Safety: steer angle limits, MAX_TORQUE ≤ 1.0 Nm (raw 100), lka_active bit 52.
- ALT_EPS_BUS flag = Altima only (EPS on C-CAN vs V-CAN). Not a new-architecture signal.
- Checksum: CRC-8/J1850 poly 0x1D, init 0x00, xorout 0xFF over bytes 0–6 (opendbc car/crc.py).
- No openpilot/opendbc issues or PRs mention Z / RZ34.

## Capturing a raw Vehicle CAN log (CONSULT-III plus vs CANable)
- **CONSULT-III plus does NOT export raw CAN frames.** Official manual
  (`nissan-techinfo.com/docs/consult-iii-plus/manual/ENG/...`):
  - Data Monitor (04_02_01) records selected ECU signal values at a sampling rate; saved as `.dm`,
    exportable as `Flying Graph(*.txt)` signal-value tables (05_05_00) — decoded items, no IDs/frame bytes.
  - CAN Diag Support Monitor (04_11_00) shows CAN communication status viewed from a selected ECU
    (print/save diagnosis result) — status, not a bus trace.
  - VDR (04_15_01) records the same Data Monitor-style items in the VI.
- So a replayable raw log needs a bus tap: CANable on **Vehicle CAN at M109 pins 9/10** (see
  `docs/HARNESS.md`), `bench/zbench.py capture` in the car. A J2534 pass-through with a raw-bus logger is
  another option, but the CANable is already the known-good path. CONSULT Data Monitor is still useful
  for logging EPS signal names alongside the raw capture.

## Dead ends / not found
- No RZ34 DBC, CAN dump, or EPS reverse-engineering anywhere public (EN/JP/RU).
- 2service.tokyo = translated other-make content mislabeled as Nissan — ignore.
- forum.comma.ai no longer resolves; community is Discord + GitHub.
