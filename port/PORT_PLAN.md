# openpilot port plan — Nissan Z (RZ34) direct-rack port

Approach (decided): no spare-rack bench. Tap **Vehicle CAN** in the car and bring the Z up as a new
opendbc platform whose lateral control is **injected directly on Vehicle CAN** (not via the ADAS module).
The car's EPS is on Vehicle CAN with the ECM/BCM/ABS/steering-angle sensor — see `docs/esm/FINDINGS.md`.

## Phase 0 — connection & read-only capture (no writes)
1. Build/obtain the Vehicle-CAN tap (`docs/HARNESS.md`): 8CH CAN gateway connector M109 pin 9 (CAN-H),
   10 (CAN-L), ground; comma power via OBD.
2. **Sniff with wheels-off-ground safety posture** (front axle on stands) or at least engine off/ignition
   on, then a slow parking-lot drive with a separate logger (CANable/PCAN + python-can `listen`), OR
   record a comma route with the Z in dashcam mode on a fork (openpilot records qlog/CAN for cabana).
   Collect: idle bus, engine running, steering turned lock-to-lock, ICC set, ACC buttons, brake/gas,
   speeds.
3. UDS discovery from the tap (or OBD): request/response IDs for the EPS ("EPS/DAST 3"), read part
   number DID (0xF187). Compare against the IDs we expect (0x742→0x762 guess).
4. Answer from the capture: which ID is the Nissan LKAS/steer command (is it 0x169?), status frames
   (0x185? 0x002?), wheel speeds, gas/brake, cruise state/buttons, gear, steering angle/torque.

## Phase 1 — opendbc platform skeleton
- `opendbc/car/nissan/values.py`: add `CAR.NISSAN_Z` (+ `NissanSafetyFlags` if needed — Z EPS is on
  Vehicle CAN like most Nissans; likely no ALT_EPS_BUS).
- `fingerprints.py`: Z fwdCamera/ECM fingerprint entries once known.
- DBC (`opendbc/dbc/generator/nissan/nissan_z_2023.dbc`): derive from the captured log via cabana; start
  from the existing Nissan DBC if IDs align (0x169 LKAS is the hypothesis).
- `carstate.py`: speed, steering angle/torque, steering pressed, gas, brake, cruise state, gear.
- `carcontroller.py`: send steer frame (`lkas_frame.py` layout verified against opendbc), HUD if any.
- `safety/modes/nissan.h`: TX allowlist for the Z + limits (steer angle limits, max torque ≤ 1 Nm).
- `interface.py` / `values.py`: flags; steering control type `angle` (as Nissan).
- Harness definition: a new "Nissan Z" harness type (Vehicle CAN tap, no ADAS relay).

## Phase 2 — in-car inject tests (wheels off ground)
1. Ignition ON, front wheels in the air; ensure no person near the rack/tires.
2. Start emitting the candidate steer frame at 0.1–0.2 Nm, ±1–2° ramps, 100 Hz; watch status frame
   (LKAS_ACTIVE/LKAS_STATUS) and whether the wheels move.
3. If nothing: the rack needs enable conditions. The ESM signal chart names them:
   **EPS assist request** + **engine status** (ECM), **drive mode** (BCM), **vehicle speed** (ABS),
   **steering angle sensor** (STRG). The car itself supplies all of these when running → an in-car test
   has a big advantage over a bare bench rack: all real traffic is present. Just listen for what
   openpilot must not disturb.
4. Check DTCs (CONSULT or UDS) — especially C1602 (NO TUNING SET), C1609 (CAN VHCL SPEED), U1000.

## Phase 3 — longitudinal
- Z ICC is standard (full-speed follow 30–135 km/h, throttle/brake via ECM/ABS). Determine whether the
  ICC button frames and gas/brake path can be driven by openpilot (the Nissan port already sends
  `create_steering_control`; long control via `0x20b`-style cruise buttons or throttle is TBD).

## Phase 4 — upstream
- Car port docs: docs.comma.ai/how-to/car-port/ — PR to opendbc with fingerprint + DBC + safety tests.
- Safety tests: `opendbc/safety/tests/test_nissan.py` pattern.

## Next actions (ordered)
- [ ] Get the CAN adapter + M109 connector pigtail / breakout.
- [ ] Read-only sniff logged for 5–10 min idle + wheel-turn + slow drive; hand to Cabana.
- [ ] Write `nissan_z_2023.dbc` draft from the log (even partial: steer cmd + status + speed).
- [ ] Draft `CAR.NISSAN_Z` stubs against a fork of opendbc.
- [ ] First in-car injection with front axle on stands.
