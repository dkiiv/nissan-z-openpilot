"""Automated bench bring-up sequence (`zbench rehearse`).

Runs the ordered bench test in one command and writes logs + a JSON/text report:
  1. listen-only capture (does the EPS transmit anything on power-up?)
  2. UDS probe 0x742->0x762 (+ sweep 0x740..0x750 if silent)
  3. synthetic Nissan-family baseline + neutral 0x169 LKAS frames
  4. same baseline with a gentle 0x169 steering ramp, 0x002 steering angle follows it
  5. UDS DTC read after the steering test
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable, Optional

from lkas_frame import (
    LKAS_ID,
    STEER_TORQUE_SENSOR_ID,
    decode_steer_status,
)
from . import __version__, uds
from .clock import EpochClock, now
from .logs import LogFrame, read_log, summarize, write_candump
from .replay import (
    SteerProfile,
    format_status_line,
    make_profile,
    replay_summary,
    run_replay,
)
from .synthetic import synthetic_frames


def analyze_rx_log(path: str | Path, status_id: int = STEER_TORQUE_SENSOR_ID) -> dict:
    """Summarize an RX log: ids seen, 0x185 status decode, steering-angle range."""
    try:
        frames = read_log(path)
    except Exception as e:
        return {"error": str(e), "frames": 0}
    status = [decode_steer_status(f.data) for f in frames
              if f.arb_id == status_id and not f.extended and len(f.data) == 8]
    out: dict = {
        "frames": len(frames),
        "ids": [f"0x{x:03X}" for x in sorted({f.arb_id for f in frames})],
        "status_frames": len(status),
    }
    if status:
        angles = [s["steer_angle_deg"] for s in status]
        out.update({
            "steer_angle_min_deg": round(min(angles), 3),
            "steer_angle_max_deg": round(max(angles), 3),
            "steer_angle_span_deg": round(max(angles) - min(angles), 3),
            "lkas_active_seen": any(s["lkas_active"] for s in status),
            "lkas_status_seen": sorted({s["lkas_status"] for s in status}),
            "lkas_status_names": sorted({s["lkas_status_name"] for s in status}),
            "last_status": {k: v for k, v in status[-1].items()},
        })
    return out


def _read_dtcs(bus, tx_id: int, rx_id: int, timeout: float) -> dict:
    resp = uds.isotp_request(bus, tx_id, rx_id, bytes([0x19, 0x02]), timeout)
    out: dict = {"raw": uds.format_uds(resp), "dtcs": []}
    if resp and len(resp) >= 3 and resp[0] == 0x59 and resp[1] == 0x02:
        body = resp[3:]
        for i in range(0, len(body) - 3, 4):
            out["dtcs"].append(uds.format_dtc_record(body[i:i + 4]))
    return out


def _probe_summary(res: dict) -> dict:
    return {
        "tester_present": uds.format_uds(res.get("tester_present")),
        "session_default": uds.format_uds(res.get("session_default")),
        "session_extended": uds.format_uds(res.get("session_extended")),
        "dids": {f"0x{k:04X}": uds.format_uds(v) for k, v in res.get("dids", {}).items()},
        "dtc": uds.format_uds(res.get("dtc")),
    }


def rehearse(
    bus,
    outdir: str | Path,
    *,
    speed_kph: float = 60.0,
    listen_s: float = 3.0,
    baseline_s: float = 3.0,
    steer_profile: Optional[SteerProfile] = None,
    steer_id: int = LKAS_ID,
    steer_hz: float = 100.0,
    status_id: int = STEER_TORQUE_SENSOR_ID,
    tx_id: int = uds.DEFAULT_TX_ID,
    rx_id: int = uds.DEFAULT_RX_ID,
    uds_timeout: float = 0.5,
    sweep_if_silent: bool = True,
    out: Callable[[str], None] = print,
) -> dict:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    if steer_profile is None:
        steer_profile = make_profile(3.0, torque_nm=0.2, ramp_s=1.0, hold_s=1.0,
                                     release_s=1.0, delay_s=1.0)
    lines: list[str] = []

    def log(msg: str) -> None:
        lines.append(msg)
        out(msg)

    report: dict = {
        "tool": "zbench rehearse",
        "version": __version__,
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "speed_kph": speed_kph,
        "steer_id": f"0x{steer_id:03X}",
        "status_id": f"0x{status_id:03X}",
        "uds": {"tx": f"0x{tx_id:03X}", "rx": f"0x{rx_id:03X}"},
        "steps": {},
    }

    # 1) listen-only
    log(f"1) listen-only for {listen_s:g}s ...")
    try:
        frames: list[LogFrame] = []
        epoch = EpochClock()
        t0 = now()
        while now() - t0 < listen_s:
            msg = bus.recv(timeout=0.05)
            if msg is not None:
                frames.append(LogFrame(epoch.time(), msg.arbitration_id, bytes(msg.data),
                                       bool(msg.is_extended_id)))
        listen_log = outdir / "01_listen.log"
        write_candump(listen_log, frames)
        rows = summarize(frames)
        report["steps"]["listen"] = {
            "seconds": listen_s,
            "frames": len(frames),
            "ids": {f"0x{r['id']:03X}": r["count"] for r in rows},
            "log": str(listen_log),
            "rx_analysis": analyze_rx_log(listen_log, status_id),
        }
        log(f"   -> {len(frames)} frames, ids: "
            + (", ".join(f"0x{r['id']:03X}={r['count']}" for r in rows) or "none"))
    except Exception as e:  # keep going; a later step may still work
        report["steps"]["listen"] = {"error": f"{type(e).__name__}: {e}"}
        log(f"   -> error: {e}")

    # 2) UDS probe (+ sweep if silent)
    log("2) UDS probe ...")
    try:
        uds_lines: list[str] = []

        def uds_out(s: str) -> None:
            uds_lines.append(s)
            log("   " + s)

        res = uds.probe(bus, tx_id=tx_id, rx_id=rx_id, timeout=uds_timeout, out=uds_out)
        report["steps"]["uds_probe"] = _probe_summary(res)
        if sweep_if_silent and res.get("tester_present") is None:
            log("   no TesterPresent response; sweeping 0x740..0x750 ...")
            sweep_lines: list[str] = []
            responders = uds.sweep(bus, 0x740, 0x750, timeout=0.15,
                                   out=lambda s: (sweep_lines.append(s), log("   " + s)))
            report["steps"]["uds_sweep"] = {
                "range": "0x740-0x750",
                "responders": [f"0x{x:03X}" for x in responders],
            }
    except Exception as e:
        report["steps"]["uds_probe"] = {"error": f"{type(e).__name__}: {e}"}
        log(f"   -> error: {e}")

    # 3) synthetic baseline + neutral 0x169 LKAS frames
    log(f"3) synthetic Nissan-family baseline @ {speed_kph:g} kph + neutral 0x169 for {baseline_s:g}s ...")
    try:
        neutral = make_profile(0.0, torque_nm=0.0, ramp_s=0.5, hold_s=0.0, release_s=0.5, delay_s=0.1)
        base_frames = synthetic_frames(baseline_s, speed_kph=speed_kph, profile=None)
        base_rx = outdir / "03_baseline_rx.log"
        stats = run_replay(
            bus, base_frames, duration=baseline_s, steer=neutral,
            steer_id=steer_id, steer_hz=steer_hz, status_id=status_id,
            rx_out_path=str(base_rx), out=lambda s: (lines.append(s), out("   " + s)),
        )
        report["steps"]["baseline"] = {
            "summary": replay_summary(stats),
            "rx_analysis": analyze_rx_log(base_rx, status_id),
        }
        log("   -> " + replay_summary(stats))
    except Exception as e:
        report["steps"]["baseline"] = {"error": f"{type(e).__name__}: {e}"}
        log(f"   -> error: {e}")

    # 4) steering ramp on top of the synthetic baseline
    run_s = max(steer_profile.total_s + 0.5, 1.0)
    log(f"4) steering ramp: angle={steer_profile.angle_deg:+g}deg torque={steer_profile.torque_nm:g}Nm "
        f"ramp={steer_profile.ramp_s:g}s hold={steer_profile.hold_s:g}s "
        f"release={steer_profile.release_s:g}s delay={steer_profile.delay_s:g}s, run={run_s:g}s ...")
    try:
        steer_frames = synthetic_frames(run_s, speed_kph=speed_kph, profile=steer_profile)
        steer_rx = outdir / "04_steer_rx.log"
        stats = run_replay(
            bus, steer_frames, duration=run_s, steer=steer_profile,
            steer_id=steer_id, steer_hz=steer_hz, status_id=status_id,
            rx_out_path=str(steer_rx), out=lambda s: (lines.append(s), out("   " + s)),
        )
        report["steps"]["steer"] = {
            "profile": {
                "angle_deg": steer_profile.angle_deg,
                "torque_nm": steer_profile.torque_nm,
                "ramp_s": steer_profile.ramp_s,
                "hold_s": steer_profile.hold_s,
                "release_s": steer_profile.release_s,
                "delay_s": steer_profile.delay_s,
                "steer_hz": steer_hz,
            },
            "summary": replay_summary(stats),
            "rx_analysis": analyze_rx_log(steer_rx, status_id),
        }
        log("   -> " + replay_summary(stats))
        ax = report["steps"]["steer"]["rx_analysis"]
        if ax.get("status_frames"):
            log(f"   -> status frames={ax['status_frames']} angle_span={ax.get('steer_angle_span_deg')}deg "
                f"lkas_active_seen={ax.get('lkas_active_seen')} lkas_status={ax.get('lkas_status_seen')}")
        else:
            log("   -> no 0x185 status frames received during steering test")
    except Exception as e:
        report["steps"]["steer"] = {"error": f"{type(e).__name__}: {e}"}
        log(f"   -> error: {e}")

    # 5) DTCs after the steering test
    log("5) UDS DTC read ...")
    try:
        dtc = _read_dtcs(bus, tx_id, rx_id, uds_timeout)
        report["steps"]["dtc_after"] = dtc
        log("   -> " + dtc["raw"])
        for d in dtc["dtcs"]:
            log("      " + d)
    except Exception as e:
        report["steps"]["dtc_after"] = {"error": f"{type(e).__name__}: {e}"}
        log(f"   -> error: {e}")

    report["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (outdir / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    (outdir / "report.txt").write_text("\n".join(lines) + "\n")
    log(f"report: {outdir / 'report.json'}")
    return report
