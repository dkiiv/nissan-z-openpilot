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

## Model-year split (check your car first)

- **2023–2024 Z: 3CH CAN gateway, connector M22, Sumitomo TH16FW-NH (16-way, 0.64 mm 025).**
  Located **behind the instrument lower panel LH** (driver-side lower dash); the ESM removal is just that
  panel + one mounting screw + harness clip + connector. Populated pins 1–14: 1 Vehicle CAN-H (LA/L),
  2 Vehicle CAN-L (LA/P), 3/4 Diagnostic CAN H/L, 5 ignition, 6/7 ground, 8 battery, 9/10 & 13/14 IT CAN
  H/L, 11/12 Diagnostic CAN H/L.
  - Factory harness plug: **6098-5279** (TH16FW-NH, female-terminal housing)
  - Mating half (adapter's other end): **6098-5281** (TH16MW-NH, male-terminal housing)
- **2025–2027 Z: 8CH CAN gateway, connector M109, Sumitomo TH32FW-NH (32-way).**
  Located behind the instrument panel (ESM removal procedure = remove instrument panel assembly).
  Populated pins 9–16 and 27–32: 9 Vehicle CAN-H (LA/L), 10 Vehicle CAN-L (LA/P), 11/12 & 27/28 IT CAN
  H/L, 13/14 & 29/30 Diagnostic CAN H/L, 15 & 31 ground, 16 ignition, 32 battery.
  - Factory harness plug: **6098-5287** (TH32FW-NH, female-terminal housing)
  - Mating half: **6098-5289** (TH32MW-NH, male-terminal housing)

- **2025+ easier-access lead:** the Z1 / Visconti / Sonictuned "gateway bypass" (tuning) harness installs
  behind the glove box by plugging inline at the **TPMS module connector** (not at the 8CH gateway) and
  adds a secondary OBD-II port for ECU flashing on gateway-locked 2025+ cars. The TPMS module is on
  Vehicle CAN (same bus as EPS/ECM), so this may be a much easier Vehicle CAN tap than removing the
  instrument panel to reach M109. Verify the secondary port exposes raw Vehicle CAN on OBD pins 6/14 with
  no added termination before relying on it; if it does, it is a ready-made tap.
  - Z1 Motorsports "Z1 25+ Nissan Z Tuning Harness": SKU **Z1-83905**, Z1 item 83905 —
    https://www.z1motorsports.com/tuning/z1-motorsports/z1-25-nissan-tuning-harness-p-83905.html ;
    install manual: https://cdn.z1motorsports.com/upload/Install_Z1_25+_Z_Tuning_Harness.pdf
  - Visconti Tuning "400Z Gateway Bypass Harness": SKU **VR30-GW-Z**, $195 —
    https://www.viscontituning.com/products/nissan-400z-gateway-bypass-harness
  - Sonictuned "2025+ Z CAN harness": $100 — https://www.sonictuned.com/product-page/2025-z-can-harness
  - To log with the CANable, mate the harness's OBD-II socket with a standard OBD-II male pigtail:
    pin 6 CAN-H, pin 14 CAN-L, pin 4/5 ground (CANable terminator OFF). A comma/grey panda plugs
    straight into the same OBD-II socket; `zbench --interface panda` talks to it directly (no openpilot).
  - Xbox-controller proof of concept: `zbench drive --interface panda --yes` (or `--interface gs_usb`)
    streams 0x169 from the controller; hold LB deadman, left stick X steers, B/Ctrl-C quits and sends
    neutral. See `bench/README.md` for `panda-test`, `gamepad-test`, and controller mapping.

## Sourcing the gateway inline tap (no cutting the factory loom)

Both connectors are **Sumitomo NH series**, unsealed, 0.64 mm (025) terminals, natural/white. An inline
tap needs **one of each housing**: the male-terminal housing accepts the factory plug, the female-terminal
housing plugs into the module.

**2023–2024 (M22, TH16FW-NH):** 6098-5281 (M) accepts the factory 6098-5279 (F) plug; the adapter's
6098-5279 (F) end plugs into the gateway.

| Side | Sumitomo p/n | Series code |
|---|---|---|
| Factory harness plug M22 | **6098-5279** | TH16FW-NH |
| Adapter's other end | **6098-5281** | TH16MW-NH |

**2025–2027 (M109, TH32FW-NH):**

| Side | Sumitomo p/n | Series code |
|---|---|---|
| Factory harness plug M109 | **6098-5287** | TH32FW-NH |
| Adapter's other end | **6098-5289** | TH32MW-NH |

Terminals (0.64 mm / 025, tin-plated; same terminals for 16-way and 32-way):
- 0.22–0.5 mm² (22–20 AWG): female **8240-0552**, male **8230-5379**
- 0.75 mm² (18 AWG): female **8240-0523**, male **8230-5380**
- The exploded view shows a retainer (TPA); it is not listed as a separate orderable part on Sumitomo's
  product page, so confirm with the seller that it comes with the housing.

Sources (checked 2026-12):
- **Corsa Technic** (US, 16-way kits include housing + 16 contacts, 24–20 AWG):
  **6098-5279** (F) kit $3.96 — https://www.corsa-technic.com/item.php?item_id=2394 ;
  **6098-5281** (M) kit $3.26 — https://www.corsa-technic.com/item.php?item_id=2393
- **Eastern Beaver** (Japan):
  - 16 Pin 6098-5279/6098-5281: female $3.14, male $3.45, **set $6.50** "complete with terminals"
    https://www.easternbeaver.com/product/16-pin-sumitomo-nh-025-connector/
  - 32 Pin 6098-5287/6098-5289: female $4.40, male $4.61, **set $8.81** "complete with terminals"
    https://www.easternbeaver.com/product/32-pin-sumitomo-nh-025-connector/
  Ask which terminal gauge is included and whether retainers are included; buy spare terminals to practice.
- **Auto Click UK** (genuine Sumitomo, singles in stock): 6098-5279 £0.65, 6098-5281 £1.70, 6098-5287
  £1.30, 6098-5289 £0.95; terminals 8240-0552 £0.12 (0.22–0.5 mm²), 8240-0523 £0.22 (0.75 mm²),
  8230-5379 £0.08 (0.22–0.5 mm²). https://www.auto-click.co.uk/6098-5279 ·
  https://www.auto-click.co.uk/6098-5281 · https://www.auto-click.co.uk/6098-5287 ·
  https://www.auto-click.co.uk/6098-5289
- Final Conn / C-connector / AliExpress: cheaper copies or quote-based; prefer genuine Sumitomo for the
  car-side connectors.

Pass **all populated pins** straight through pin-for-pin (the gateway is powered through its ground/
ignition/battery pins), and break out a short twisted pair from the Vehicle CAN-H/CAN-L pins plus ground
to the CANable: 2023–24 M22 pins **1/2** (+ 6 or 7); 2025+ M109 pins **9/10** (+ 15 or 31). No extra
120 Ω on a live car bus; bench-only buses need one.

## The tap that works: Vehicle CAN at the CAN gateway
- **2023–2024:** gateway connector **M22** is a 16-pin **TH16FW-NH** (white), behind the instrument lower
  panel LH. `jtmwb5918gb.pdf`: **pin 1 Vehicle CAN-H** (LA/L), **pin 2 Vehicle CAN-L** (LA/P), 3/4
  Diagnostic CAN, 5 ignition, 6/7 ground, 8 battery, 9/10 IT CAN, 11/12 Diagnostic CAN, 13/14 IT CAN.
- **2025–2027:** gateway connector **M109** is a 32-pin **TH32FW-NH** (white), behind the instrument
  panel. `jtmwb7114gb.pdf`: **pin 9 — Vehicle CAN-H** (LA/L), **pin 10 — Vehicle CAN-L** (LA/P),
  pin 15/31 — ground (B), pin 16 — ignition (G), pin 32 — battery (LA/L); pins 11/12 & 27/28 IT CAN,
  13/14 & 29/30 Diagnostic CAN. Populated pins are 9–16 and 27–32.
  - *verify pin numbers against the PDF visually — column extraction can shuffle rows.*
- Other Vehicle-CAN nodes are also valid taps (ADAS control unit B106, EPS module E201 — but the EPS
  connector is deep in the wheel-arch harness; the 2023–24 gateway is behind the driver lower dash panel).
- What openpilot needs from the tap: CAN-H, CAN-L, ground (120 Ω termination is already in the car;
  a short tap stub is fine). Power for the comma comes from **comma power via OBD-C** as usual.
- **DIY harness:** inline adapter with the matching Sumitomo NH housings above → 3-wire pigtail
  (CAN-H, CAN-L, GND) to the comma/CANable. Or tap at the ADAS/EPS connector with the same approach.
- **Passive sniff without cutting anything:** do it through the inline tap above, not by piercing wires.
  1. Ignition off. Unplug the gateway connector (2023–24: M22; 2025+: M109) by pressing its lock tab; do
     not pry the housing or pull on the wires.
  2. Plug the inline adapter in between: the Sumitomo **female-terminal** housing into the gateway
     (2023–24: 6098-5279; 2025+: 6098-5287) and the factory plug into the **male-terminal** housing
     (2023–24: 6098-5281; 2025+: 6098-5289). Wire all populated pins straight through (2023–24: pins 1–14;
     2025+: pins 9–16 and 27–32), including ground/ignition/battery.
  3. Bring out a short twisted pair to the CANable: **2023–24 M22 pin 1 CAN-H, pin 2 CAN-L**, ground from
     pin 6 or 7; **2025+ M109 pin 9 CAN-H, pin 10 CAN-L**, ground from pin 15 or 31. Keep the stub under
     ~15 cm and twisted; power the CANable from USB, not the car.
  4. **Do not add termination on the car.** The live Vehicle CAN bus is already terminated at both ends
     (~60 Ω measured across the CAN-H/CAN-L pins with the vehicle off). Make sure the CANable's own 120 Ω
     terminator is OFF/jumper open. Only a bench-only bus (rack + adapter with no other nodes) gets a
     120 Ω resistor across CAN-H/CAN-L.
  5. Ignition on / engine running, then `zbench.cmd monitor` or `zbench.cmd capture`.
- Never use piercing probes, T-pins, or paperclips on the connector. If you need to sniff before the
  adapter arrives, use proper 0.64 mm back-probe pins from the wire side with the connector still mated
  and ignition off, but the inline adapter is the repeatable zero-touch path. Unplugging/replugging the
  gateway can store U-codes; clear them with CONSULT afterwards.

## Software is the bigger half (opendbc port)
The Z is not in openpilot's supported-car list → comma falls back to **dashcam mode** regardless of harness.
Port work (see `port/PORT_PLAN.md`): fingerprint + car values, DBC from the sniff (Z CAN IDs are unknown),
CarState, CarController (send steer frame), safety TX allowlist & limits, harness definition.
