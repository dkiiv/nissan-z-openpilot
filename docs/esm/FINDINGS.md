# ESM findings — Nissan Z (RZ34) EPS / coding / CAN
Source: Nissan TechInfo service manuals 2023–2026 (SM23E00Z34U5, SM24E00Z34U10, SM25E00Z34U8,
SM26E00Z34U6). Section "STEERING > STEERING CONTROL SYSTEM" unless noted. Page IDs in ( ).

## 1. EPS hardware and the "coding" surface
- The steering gear assembly **integrates** the EPS motor, power steering torque sensor and power
  steering control module (SIEMDU-01204368). CONSULT names the module **"EPS/DAST 3"**.
- CONSULT functions for EPS (SIEMDU-01204378): Self Diagnostic Result, Data Monitor, ECU Identification
  (shows part number), **Re/programming, Configuration**, CAN Diag Support Monitor.
- **Re/programming, Configuration = "vehicle specification (parts number)" read/store/write.**
  - Before replacing module: read + store vehicle specification (part number) from the module.
  - After replacing: write it back (can also use "EPC linked" to pull the part number from EPC).
  - Work Procedure (SIEMDU-01204394): save "Operation Log" before replacement (contains module part
    number); after replacement: programming, then **steering angle sensor neutral position adjustment**,
    then self-diagnosis "EPS/DAST 3" + erase memory.
  - Programming conditions: ignition ON, electric load OFF, steering wheel not being turned,
    12V battery 12–13.5 V, vehicle speed 0.
- **There is NO adaptation-channel / setting list for the EPS.** The only configurable data is the
  module's part-number "vehicle specification". By contrast the BCM has a real Configuration list
  (SIEMDU-01205339) with setting items (AUTO LIGHT MODE4/MODE7, UNLOCK WITH SHOCK, telematics, drive
  mode selector MODE1/2/3 …). No lane-keep/ProPilot item exists anywhere in the steering section.
- DTC **C1602-01 "NO TUNING SET"** = module info not the same (programming incomplete) → fail-safe
  "constant steering assist level state". EPS DTC list (SIEMDU-01204386): C1143 ST ANG SEN CIRCUIT,
  C1601 BATTERY VOLT, C1602 NO TUNING SET, C1604 TORQUE SENSOR, C1606 EPS MOTOR, C1607 EEPROM,
  C1608 CONTROL UNIT, C1609 CAN VHCL SPEED, U1000 CAN COMM CIRCUIT, U1010 CONTROL UNIT(CAN).
  No LKAS/lane-related DTCs exist.

## 2. EPS signals (System Description SIEMDU-01204370 + CAN Signal Chart SIEMDU-01205402)
Inputs (via CAN unless noted): **ECM** – engine status signal, **EPS assist request signal**;
**ABS** – vehicle speed; **steering angle sensor (STRG)** – steering angle; **combination meter** –
vehicle speed; **BCM** – drive mode signal. Torque sensor is internal.
Outputs: to ECM – battery supply current signal, **EPS torque on signal**; to meter – **power steering
warning lamp signal**.
- Data Monitor items (CONSULT): BATTERY VOLT, STEERING TORQUE, STEERING ANGLE SIGNAL, MOTOR CURRENT,
  MOTOR TORQUE COMMAND (not used), C/U TEMP, **ASSIST LEVEL %**, VEHICLE SPEED, WARNING LAMP,
  STEERING ANGLE SENSOR STATUS, ENGINE STATUS, EAT PROTECT STATUS, ST TORQUE FLAG (not used),
  STOP/START STATUS (not used).
- Fail-safe: stops EPS (manual steering) or "constant steering assist level state"; overload
  protection reduces assist after sustained full steering.

## 3. CAN topology (CAN System Specification Chart SIEMDU-01205399)
- **Vehicle CAN**: ECM, **ADAS control unit**, airbag, BCM, combination meter, **steering angle
  sensor**, TPMS, **8CH CAN gateway**, electric shift, A/C amp, BOSE amp (variant), **ABS**,
  **power steering control module**, TCM, IPDM E/R.
- **ITS CAN**: ADAS control unit, side radar LH/RH, **front camera unit ("LANE" in signal chart)**,
  sonar control unit.
- **Chassis CAN**: ADAS control unit, distance sensor.
- **IT CAN**: 8CH gateway, AV control unit, TCU.
- **Diagnostic CAN**: 8CH gateway, DLC (OBD).
→ The Z EPS sits on **Vehicle CAN**, same bus as ECM/BCM/ABS/steering angle sensor/ADAS control unit.

## 4. EPS wiring / bench pinout (WD PDF `images/WD_pdf/jtgwa6096gb.pdf`)
Power Steering Control Module connector (E201, Y02FB-1V):
**1 = CAN-L (P)**, **2 = CAN-H (L)**, **3 = IGNITION POWER SUPPLY (R)**, **7 = 12V BATTERY POWER SUPPLY
(W)**, **8 = GROUND (B)**. Torque sensor: 2 data lines (E204/E205 area). Battery feed via IPDM E/R
(100A + 10A fuses).  (Column extraction can jumble connector numbers — verify the connector id in the
PDF visually; pins 1/2/3/7/8 signals are unambiguous.)

## 5. Driver assistance on the Z (what exists instead of lane-keep)
- ADAS control unit ("ICC"): config via CONSULT Read/Write Configuration or **Manual Configuration**
  by part number (last 5 digits from EPC) (SIEMDU-01206094, SIEMDU-01206096).
- **Front camera unit ("LANE") configuration requires a network connection** — CONSULT downloads
  config data generated fresh on the server each time (SIEMDU-01206531). Camera aiming J-52266-2.
- Signal chart: LANE (camera, ITS CAN) transmits *Detected lane condition signal, Pedestrian ahead,
  Vehicle ahead* → received by **ICC** (ADAS control unit). LANE receives turn indicator + vehicle
  speed. **No lane signal is sent to EPS.**
- LDW action test (SIEMDU-01206534): **steering wheel vibration only** (≥ ~60 km/h); no steering
  torque is applied. So the Z really has no lane-centering and no LKAS command in any module.

## 6. What this means for the direct-rack openpilot port
- Confirms the rack has **no hidden LKA config toggle** (unlike a VW MQB adaptation channel): EPS config =
  part number only; no lane-keep DTC/flag/setting exists. Any lane-keep on the Z must come from
  injecting a steer command the rack accepts (or reflashing/changing EPS firmware, which the ESM does
  not describe and is not a CONSULT function).
- The rack's normal-assist acceptance preconditions to emulate on the bench: engine status +
  **EPS assist request** from ECM (emulate on the bench!), drive mode (BCM), vehicle speed (ABS),
  steering angle sensor (STRG) — plus torque sensor internally. Watch DTCs C1609 (CAN VHCL SPEED) /
  U1000 / C1602 to know what it is missing.
- EPS is on Vehicle CAN → bench interface is a plain 500 kbit/s CAN (verify baud from the "CAN
  fundamental" section; not CAN-FD per the ESM's CAN circuits).
- Next open question: does the Z EPS accept a Nissan-style 0x169 LKAS frame (or a Z-specific variant)?
  Requires the bench rack + sniff (no OEM LKAS traffic exists to diff). UDS address on the Z's EPS:
  check via "EPS/DAST 3" (probe 0x742→0x762 first, then the gateway path).
