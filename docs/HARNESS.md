# Harness & connection — Nissan Z (RZ34) + comma 4

## Short answer: comma's off-the-shelf Nissan harnesses do NOT apply to the Z
- The two Nissan harness variants (Nissan A / Nissan B connectors) are built to plug into the
  **ADAS module** connectors of the four supported Nissans (X-Trail 2017, Leaf 2018-23, Rogue 2018-20,
  Altima 2019-24). Per comma's wiki: "The Nissan harness needs to be plugged into the ADAS module".
- The Z is a different electrical platform (Nissan/Alliance 8CH CAN gateway architecture):
  - **Vehicle CAN** (EPS, ECM, BCM, ABS, steering angle sensor, ADAS control unit, combination meter,
    TPM, e-shift, A/C, BOSE amp, TCM, IPDM E/R)
  - **ITS CAN** (front camera "LANE", side radars, sonar) — behind the ADAS control unit
  - **Chassis CAN** (distance sensor) — behind the ADAS control unit
  - **IT CAN** (gateway, AV head unit, TCU)
  - **Diagnostic CAN** (gateway ↔ OBD DLC)
  Its ADAS control unit connector is a new part (B106 series; see `docs/esm/2025Z/sie/images/WD_pdf/jtowa6805gb.pdf`),
  not the older ADAS-module plug.
- More importantly: the Z's ADAS control unit has **no lane-keep feature** and never sends a steering
  command. openpilot must transmit the steer frame on **Vehicle CAN** itself. An OEM-harness-style relay
  through the ADAS module is not a thing on the Z — it is a pure listen+inject tap on Vehicle CAN.
- The OBD-II DLC is on the **Diagnostic CAN**, one hop behind the **8CH CAN gateway**. That gateway forwards
  diagnostic traffic to modules; whether it forwards arbitrary broadcast frames from the DLC to Vehicle CAN
  is undocumented and unlikely. Treat OBD-only as a test to run (sniff whether 0x169 can be sent that way),
  not as the plan.

## The tap that works: Vehicle CAN at the 8CH CAN gateway
- Gateway connector **M109** is a 32-pin **TH32FW-NH** (white). From the WD (`jtmwb7114gb.pdf`):
  - **pin 9 — Vehicle CAN-H** (wire LA/L)
  - **pin 10 — Vehicle CAN-L** (wire LA/P)
  - pin 15 — ground (B); pin 16 — ignition power (G); pin 32 — battery power (LA/L)
  - (pins 11/12 IT CAN, 13/14 Diagnostic CAN — do not touch)
  - *verify pin numbers against the PDF visually — column extraction can shuffle rows.*
- Other Vehicle-CAN nodes are also valid taps (ADAS control unit B106, EPS module E201 — but the EPS
  connector is deep in the wheel-arch harness; the gateway is behind the dash near the fuse block/J/B).
- What openpilot needs from the tap: CAN-H, CAN-L, ground (120 Ω termination is already in the car;
  a short tap stub is fine). Power for the comma comes from **comma power via OBD-C** as usual.
- **DIY harness:** breakout on M109 (need TH32FW-NH mating housing + terminals; or use a
  generic 32-pin TH-series pigtail) → 4-wire pigtail to the comma harness box's CAN port. Or tap at the
  ADAS control unit connector with the same approach.
- Before buying/making the harness: passive sniff with any CAN adapter (CANable 2.0 FD / PCAN-USB FD)
  at M109 pin 9/10 with 120 Ω test termination *as a parallel tap on a live bus* — the bus already has
  termination at its ends, so just tap the two wires (do NOT add another 120 Ω in parallel on a live bus;
  only for a bench-only bus).

## Software is the bigger half (opendbc port)
The Z is not in openpilot's supported-car list → comma falls back to **dashcam mode** regardless of harness.
Port work (see `port/PORT_PLAN.md`): fingerprint + car values, DBC from the sniff (Z CAN IDs are unknown),
CarState, CarController (send steer frame), safety TX allowlist & limits, harness definition.
