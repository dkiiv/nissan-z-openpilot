# Nissan TechInfo — Z (RZ34) ESM crawl plan (1-day window)

Buy: RESOURCES → SUBSCRIPTIONS → **ONE DAY $35** (Online Viewing: service manuals, TSBs).
Log in on the automation browser, then work this list. Save every page (HTML → text/markdown) to
`docs/esm/` and record page titles/URLs in `docs/esm/INDEX.md`.

## 1. Service Manual — 2023 (and 2024 if listed) Nissan Z (RZ34)
- [ ] **STC — Steering Control System**: system description, EPS control, fail-safe, component parts,
      EPS control unit pinout, EPS motor, torque sensor, removal/install, service data.
- [ ] **STC — DTC / self-diagnosis**: DTC index, data monitor items (ASSIST LEVEL, ST ANGLE SENSOR…),
      "Work support" items.
- [ ] **Configuration / ECU configuration list**: any table of Type IDs or set values for EPS /
      steering / ADAS modules. THIS IS THE MAIN PRIZE — screenshot + text.
- [ ] **LAN / CAN system**: CAN bus topology diagram, which bus the steering control (EPS) ECU sits on,
      gateway diagram, connector list. (Also check "CAN COMMUNICATION SYSTEM (w/ Central Gateway ECU)".)
- [ ] **BRM / body / meter**: driver-assist menus, LDW settings (context only).
- [ ] **Wiring diagrams**: EPS harness (power, CAN, ignition), connector numbers + pin assignments.
- [ ] **FWD camera / ICC / driver assist** section: what the camera ECU does on this car, part numbers.
- [ ] **DAS / steer angle sensor** if separate from EPS.
- [ ] **Maintenance / service data**: EPS-related specs.
- [ ] **Part number listings** (EPS control unit, EPS motor, rack, column, torque sensor).

## 2. TSBs
- [ ] Search TSBs for Z / RZ34: steering, EPS, lane departure, camera, ADAS calibration.
- [ ] Search for any Nissan TSB covering "EPS configuration" / "EPS control unit data saving" on other
      models (process mirror — useful for understanding config flow).

## 3. Useful checks while in there
- [ ] Is there a "configuration list" for the EPS with an LKA/ProPilot variant Type ID?
- [ ] Does the EPS section mention "LANE KEEP" / "LKAS" / "steering assist" at all?
- [ ] UDS/diagnostic addresses listed for the EPS (CONSULT "EPS/DAST 3" naming?).
- [ ] Wiring connector pinout → what's needed on the bench (power pins, CAN pins, wake-up).
- [ ] Any mention of vehicle-speed / VDC input required for assist to operate (bench emulation).

## 4. After the window
- Write `docs/esm/FINDINGS.md` — answers to the 4 open questions from README.
- Delete/keep login per preference; note sub expiry.
