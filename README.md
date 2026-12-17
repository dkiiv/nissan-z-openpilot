# Nissan Z (RZ34) → openpilot — direct-rack port

Goal: get openpilot steering a 2023+ Nissan Z (RZ34) by commanding the EPS rack's steer frame directly
(same architecture as the VW ODIS-coded-rack + MITM retrofit: enable the rack if needed, then inject the
LKAS frame on the rack's CAN bus). The OEM ADAS/camera not supporting lane-keep is irrelevant.

Status (2026-12-15): **ESM read done** — TechInfo 1-day pulled 2023–2027 Z service manuals (~30k pages),
84 Z TSBs, wiring diagram PDFs. Findings + archive index in `docs/esm/` (start at `docs/esm/FINDINGS.md`).
Config answer: EPS has no LKA config item (part-number-only config) → direct-rack injection is the path.
**Route decided: no spare-rack bench — tap Vehicle CAN in the car** (2023–24: 3CH CAN gateway M22 pins 1/2;
2025+: 8CH CAN gateway M109 pins 9/10 — both Sumitomo NH inline taps, see `docs/HARNESS.md`) and
bring the Z up as a new opendbc platform. See `docs/HARNESS.md` and `port/PORT_PLAN.md`.

## Open questions (in order)
1. **Config** — does the Z EPS expose a lane-keep / ProPilot Type ID or config item in CONSULT's
   configuration list? (ESM "STC" section + configuration list; Q50 DAST TSB proves Nissan steering
   modules can carry ADAS-variant Type IDs.)
2. **Protocol** — does the Z EPS accept the Nissan LKAS frame (`0x169`) — or a Z-specific equivalent —
   and what enable/handshake/vehicle-traffic does it need? (bench rack)
3. **Bus topology** — which CAN bus the EPS is on, connector/pinout, EPS UDS address (likely 0x742 → 0x762).
4. **Port** — opendbc fingerprint/DBC + safety config for CAR.NISSAN_Z; harness design for the Z bus.

## Layout
- `web/esm_server.py` — read-only browser viewer for the ESM archive (search + browse), hosted at
  **https://z.4xavior.com** (Cloudflare Tunnel `zdocs` + Access Google-only; LXC-hermes
  `esm-docs.service` on 127.0.0.1:8787). Needs the Access header, so not reachable by bare curl.
- `docs/esm-crawl-plan.md` — exact TechInfo doc set to pull while the 1-day subscription is live.
- `research.md` — facts gathered so far (part numbers, dealer tooling, CAN frames, sources).
- `bench/lkas_frame.py` — standalone 0x169 LKAS frame builder + 0x185 status decoder for bench injection;
  `bench/zbench.py` / `bench/zbench.cmd` — capture/analyze/replay/UDS bench toolkit for the CANable
  (Windows gs_usb or Linux SocketCAN); usage in `bench/README.md`.
- `bench/can_bench.py` — legacy minimal listen/inject helper; `bench/` also holds the bench BOM + test order.

## Facts at a glance
- Z rack: 49004-6GP3A → superseded 49004-6GP4A (~$2,630 new); gear 49200-6GP3A; used EPS motor ~$300 (Redline).
- Z has no ProPilot (any market); LDW is warning-only; ICC is full-speed 30–135 km/h.
- Dealer tool: CONSULT-III plus (C4 not required for Z). TechInfo viewing: 1 day $35 / 30 d $135.
- opendbc Nissan LKAS frame: 0x169; DESIRED_ANGLE 18-bit (deg = (raw−1310)·−0.01), MAX_TORQUE byte 4
  (0.01 Nm/LSB), byte 5 = 0x80, byte 6 = counter (low nibble) | bit4 LKA_ACTIVE, byte 7 = CRC-8/J1850
  (poly 0x1D, init 0x00, xorout 0xFF over bytes 0–6). Status: 0x185 STEER_TORQUE_SENSOR.
