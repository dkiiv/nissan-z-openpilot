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

## Sourcing the M109 inline tap (no cutting the factory loom)

The gateway connector is **Sumitomo NH series**, 32-way, 0.64 mm (025) terminals, unsealed, natural/white:

| Side | Sumitomo p/n | Series code | Terminal gender |
|---|---|---|---|
| Factory harness plug M109 | **6098-5287** | TH32FW-NH | Female-terminal housing (F) |
| Gateway mate / inline adapter other end | **6098-5289** | TH32MW-NH | Male-terminal housing (M) |

An inline tap needs **one of each housing**: 6098-5289 mates with the factory M109 plug, 6098-5287 plugs
into the gateway. Sumitomo lists them as each other's mating parts.

Terminals (0.64 mm / 025, tin-plated):
- 0.22–0.5 mm² (22–20 AWG): female **8240-0552**, male **8230-5379**
- 0.75 mm² (18 AWG): female **8240-0523**, male **8230-5380**
- The exploded view shows a retainer (TPA); it is not listed as a separate orderable part on Sumitomo's
  product page, so confirm with the seller that it comes with the housing.

Sources (checked 2026-12):
- **Eastern Beaver** (Japan): 32 Pin Sumitomo NH .025" connector — female 6098-5287 $4.40, male 6098-5289
  $4.61, **set $8.81** "complete with terminals" (says .5–.75 mm² / 22–18 AWG). Ask which terminal gauge
  is included and whether retainers are included; buy spare terminals to practice crimping.
  https://www.easternbeaver.com/product/32-pin-sumitomo-nh-025-connector/
- **Auto Click UK** (genuine Sumitomo, singles in stock): 6098-5287 £1.30, 6098-5289 £0.95; terminals
  8240-0552 £0.12 (0.22–0.5 mm²), 8240-0523 £0.22 (0.75 mm²), 8230-5379 £0.08 (0.22–0.5 mm²).
  https://www.auto-click.co.uk/6098-5287 · https://www.auto-click.co.uk/6098-5289
- Final Conn / C-connector / AliExpress: cheaper copies or quote-based; prefer genuine Sumitomo for the
  car-side connectors.

**Z M109 populated pins** (2025–2027 Z WD `jtmwb7114gb.pdf`; verify your year): pins **9–16 and 27–32**
(14 wires) — 9 Vehicle CAN-H (LA/L), 10 Vehicle CAN-L (LA/P), 11/12 IT CAN H/L, 13/14 Diagnostic CAN H/L,
15 & 31 ground, 16 ignition, 32 battery, 27/28 IT CAN H/L, 29/30 Diagnostic CAN H/L. Pass **all 14**
straight through pin-for-pin (the gateway is powered through 15/16/31/32), and break out a short twisted
pair from pins 9/10 plus ground (15 or 31) to the CANable. No extra 120 Ω on a live car bus; bench-only
buses need one.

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
- **Passive sniff without cutting anything:** do it through the inline tap above, not by piercing wires.
  1. Ignition off. Unplug M109 by pressing its lock tab; do not pry the housing or pull on the wires.
  2. Plug the inline adapter in between: 6098-5287 into the gateway, factory M109 plug into the 6098-5289
     side. Wire all 14 populated pins straight through (9-16, 27-32), including ground/ignition/battery.
  3. Bring out a short twisted pair: pin 9 CAN-H, pin 10 CAN-L, and ground from pin 15 or 31 to the
     CANable. Keep the stub under ~15 cm and twisted; power the CANable from USB, not the car.
  4. **Do not add termination on the car.** The live Vehicle CAN bus is already terminated at both ends
     (~60 Ω measured across pins 9/10 with the vehicle off). Make sure the CANable's own 120 Ω terminator
     is OFF/jumper open. Only a bench-only bus (rack + adapter with no other nodes) gets a 120 Ω resistor
     across CAN-H/CAN-L.
  5. Ignition on / engine running, then `zbench.cmd monitor` or `zbench.cmd capture`.
- Never use piercing probes, T-pins, or paperclips on the connector. If you need to sniff before the
  adapter arrives, use proper 0.64 mm back-probe pins from the wire side with M109 still mated and
  ignition off, but the inline adapter is the repeatable zero-touch path. Unplugging/replugging the
  gateway can store U-codes; clear them with CONSULT afterwards.

## Software is the bigger half (opendbc port)
The Z is not in openpilot's supported-car list → comma falls back to **dashcam mode** regardless of harness.
Port work (see `port/PORT_PLAN.md`): fingerprint + car values, DBC from the sniff (Z CAN IDs are unknown),
CarState, CarController (send steer frame), safety TX allowlist & limits, harness definition.
