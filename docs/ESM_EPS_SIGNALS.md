# ESM check — is there a park-assist steer signal or EPS command signal? (2026 Z)

Checked 2026Z ESM text (all years identical on these points).

## Parking assist = sonar only, no steering

BCM Data Monitor items `PARKING ASSIST DSP / SENSOR / VOLUME / RANGE` (2026 TEXT
lines ~238124–238135, and condition table ~239353–239390) are explicitly
"received from **sonar control unit**": on/off, range, volume, display. There is
no park-steer / self-parking / steering-assist function or signal in the 2023–2026
Z ESM. No LDP either — only **LDW** (Lane Departure Warning), which is warning
only (buzzer + yellow indicator, "Cancel"), handled by the ADAS control unit
(SIEMDU-01747799 fail-safe table); no steering intervention.

## EPS signal chart (what the EPS actually reads/writes)

Source: `STEERING > STEERING CONTROL SYSTEM > SYSTEM DESCRIPTION >
System Description (SIEMDU-01746094)` and `CAN Communication Signal Chart
(SIEMDU-01747073)` (2026).

| Direction | Peer | Signal |
|---|---|---|
| → EPS | ECM | engine status, **EPS assist request** |
| → EPS | ABS | vehicle speed |
| → EPS | steering angle sensor (STRG) | steering angle |
| → EPS | combination meter | vehicle speed |
| → EPS | BCM | drive mode |
| internal | — | steering torque sensor |
| EPS → | ECM | battery supply current, EPS torque on |
| EPS → | combination meter | power steering warning lamp |

CAN Signal Chart confirms EPS/DAST 3 receives only: engine status, EPS assist
request, vehicle speed, steering angle sensor signal, steering angle speed
signal, drive mode, torque-sensor internal, and transmits EPS torque on /
battery supply current / warning lamp. **No desired-angle, torque-command, or
steer-request signal from ADAS/ECM exists on the Z.**

CONSULT Data Monitor has entries `MOTOR TORQUE COMMAND` and `ST TORQUE FLAG`
both marked "(not used)" — consistent with no external command path.

## Implication

The Z EPS has no lane-keep/park-steer command input to spoof: it is a
driver-torque-assist rack (assist request is an enable from ECM, not a steering
command). Classic Nissan 0x169 LKAS injection therefore has nothing to feed on
this platform. Remaining routes if the port continues: EPS firmware/signal
research (UDS/CONSULT), or a different steering actuation approach.
