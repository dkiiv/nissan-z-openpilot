"""Timed CAN log replay + LKAS steer injection for the Nissan Z EPS bench.

Replays logged frames with their original inter-frame timing and, in parallel,
sends the Nissan LKAS 0x169 frame at a fixed rate using the openpilot frame
layout. Any logged frames on the steer ID are suppressed while injecting so
there is no counter/checksum collision from two senders.
"""
from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

import can

from lkas_frame import (
    LKAS_ID,
    MAX_ABS_ANGLE_DEG,
    MAX_TORQUE_NM,
    STEER_TORQUE_SENSOR_ID,
    build_lkas,
    decode_steer_status,
)
from .clock import EpochClock, now
from .logs import LogFrame, format_candump

MAX_STEER_RATE_DEG_S = 20.0
DEFAULT_SPEED_ANGLE_RATE = 5.0  # deg/s, matches opendbc nissan low-speed angle rate


@dataclass
class SteerProfile:
    """Desired-angle profile: delay -> ramp up -> hold -> ramp down -> neutral."""
    angle_deg: float = 0.0
    torque_nm: float = 0.2
    ramp_s: float = 1.0
    hold_s: float = 3.0
    release_s: float = 1.0
    delay_s: float = 0.5

    @property
    def active_end_s(self) -> float:
        return self.delay_s + self.ramp_s + self.hold_s + self.release_s

    @property
    def total_s(self) -> float:
        return self.active_end_s

    def state(self, t: float) -> tuple[float, float, bool]:
        """Return (desired_angle_deg, max_torque_nm, lka_active) at time t."""
        if self.angle_deg == 0.0 and self.torque_nm == 0.0:
            return 0.0, 0.0, False
        if t < self.delay_s:
            return 0.0, 0.0, False
        tau = t - self.delay_s
        if tau < self.ramp_s:
            f = tau / self.ramp_s if self.ramp_s > 0 else 1.0
            return self.angle_deg * f, self.torque_nm * f, True
        tau -= self.ramp_s
        if tau < self.hold_s:
            return self.angle_deg, self.torque_nm, True
        tau -= self.hold_s
        if tau < self.release_s:
            f = 1.0 - (tau / self.release_s if self.release_s > 0 else 1.0)
            return self.angle_deg * max(0.0, f), self.torque_nm * max(0.0, f), True
        return 0.0, 0.0, False


def default_ramp_s(angle_deg: float) -> float:
    if angle_deg == 0:
        return 0.5
    return max(0.5, abs(angle_deg) / DEFAULT_SPEED_ANGLE_RATE)


def make_profile(angle_deg: float, torque_nm: float = 0.2, ramp_s: float | None = None,
                 hold_s: float = 3.0, release_s: float | None = None,
                 delay_s: float = 0.5) -> SteerProfile:
    if ramp_s is None:
        ramp_s = default_ramp_s(angle_deg)
    if release_s is None:
        release_s = ramp_s
    p = SteerProfile(angle_deg=angle_deg, torque_nm=torque_nm, ramp_s=ramp_s,
                     hold_s=hold_s, release_s=release_s, delay_s=delay_s)
    validate_profile(p)
    return p


def validate_profile(p: SteerProfile) -> None:
    if abs(p.angle_deg) > MAX_ABS_ANGLE_DEG:
        raise ValueError(f"angle {p.angle_deg} deg exceeds +/-{MAX_ABS_ANGLE_DEG} deg safety limit")
    if not 0.0 <= p.torque_nm <= MAX_TORQUE_NM:
        raise ValueError(f"torque {p.torque_nm} Nm outside 0..{MAX_TORQUE_NM} Nm safety limit")
    if min(p.ramp_s, p.hold_s, p.release_s, p.delay_s) < 0:
        raise ValueError("ramp/hold/release/delay must be >= 0")
    if p.angle_deg != 0.0:
        if p.ramp_s <= 0:
            raise ValueError("ramp must be > 0 when steering (no step inputs)")
        rate = abs(p.angle_deg) / p.ramp_s
        if rate > MAX_STEER_RATE_DEG_S:
            raise ValueError(
                f"angle rate {rate:.1f} deg/s is too fast (max {MAX_STEER_RATE_DEG_S:g} deg/s); "
                f"use --ramp >= {abs(p.angle_deg) / MAX_STEER_RATE_DEG_S:.1f}s"
            )


@dataclass
class ReplayStats:
    elapsed_s: float = 0.0
    sent_log: int = 0
    sent_steer: int = 0
    sent_steer_active: int = 0
    max_angle_cmd_deg: float = 0.0
    max_torque_cmd_nm: float = 0.0
    dropped_log: int = 0
    rx: int = 0
    rx_ids: dict = field(default_factory=dict)
    status_updates: int = 0
    last_status: Optional[dict] = None
    max_lag_ms: float = 0.0
    interrupted: bool = False


def format_status_line(st: dict) -> str:
    return (
        "0x185: angle={:+.2f}deg driver={:+.2f}Nm lkas_tq={} lkas_active={} "
        "lkas_status={}({}) counter={} crc8_j1850={}"
    ).format(
        st["steer_angle_deg"], st["driver_torque_nm"], st["lkas_torque_raw"],
        int(st["lkas_active"]), st["lkas_status"], st["lkas_status_name"],
        st["counter"], int(st["crc8_j1850_match"]),
    )


def _enable_high_res_timer() -> bool:
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.winmm.timeBeginPeriod(1)
            return True
        except Exception:
            return False
    return False


def _disable_high_res_timer(enabled: bool) -> None:
    if enabled:
        try:
            import ctypes
            ctypes.windll.winmm.timeEndPeriod(1)
        except Exception:
            pass


def _pump_rx(bus, handle_rx: Callable, deadline_abs: float, max_poll: float = 0.002) -> None:
    """Wait until clock.now() >= deadline_abs while draining RX frames.

    Uses non-blocking recv + our own sleeping/spinning so send timing does not
    inherit OS blocking-timeout granularity (python-can's virtual bus and
    Windows thread timeouts can block ~15 ms).
    """
    while True:
        rem = deadline_abs - now()
        if rem <= 0:
            return
        msg = bus.recv(timeout=0)
        if msg is not None:
            handle_rx(msg)
            continue
        rem = deadline_abs - now()
        if rem <= 0:
            return
        if rem > 0.002:
            time.sleep(min(rem - 0.001, max_poll))
        elif rem > 0.0005:
            time.sleep(rem - 0.0005)
        else:
            while now() < deadline_abs:
                pass
            return


def run_replay(
    bus,
    log_frames: list[LogFrame],
    *,
    loop: bool = False,
    speed: float = 1.0,
    duration: Optional[float] = None,
    steer: Optional[SteerProfile] = None,
    steer_id: int = LKAS_ID,
    steer_hz: float = 100.0,
    drop_logged_steer: bool = True,
    drop_ids: Iterable[int] = (),
    status_id: int = STEER_TORQUE_SENSOR_ID,
    tail_s: float = 0.0,
    out: Callable[[str], None] = print,
    rx_out_path: Optional[str] = None,
    tx_out_path: Optional[str] = None,
    status_callback: Optional[Callable[[float, dict], None]] = None,
    stop_event=None,
) -> ReplayStats:
    """Replay log_frames on bus with optional LKAS steering profile.

    Runs in the calling thread. Stops on duration, on end of a non-looping log
    (and steer profile), on stop_event, or on Ctrl-C. Always sends a few
    neutral LKAS frames on exit if it transmitted any.
    """
    if speed <= 0:
        raise ValueError("speed must be > 0")
    if steer is not None:
        validate_profile(steer)
        if steer_hz <= 0:
            raise ValueError("steer_hz must be > 0")
    if log_frames:
        log_frames = sorted(log_frames, key=lambda f: f.t)
        t0 = log_frames[0].t
        if t0 != 0.0:
            log_frames = [LogFrame(f.t - t0, f.arb_id, f.data, f.extended) for f in log_frames]

    log_span = max((f.t for f in log_frames), default=0.0)
    loop_period = max(log_span / speed, 0.01)

    if duration is not None:
        end_t: Optional[float] = duration
    elif loop:
        end_t = (steer.total_s + tail_s) if steer is not None else None
    else:
        ends = []
        if log_frames:
            ends.append(log_span / speed)
        if steer is not None:
            ends.append(steer.total_s)
        end_t = (max(ends) if ends else 0.0) + tail_s

    drop = {int(x) for x in drop_ids}
    if steer is not None and drop_logged_steer:
        drop.add(steer_id)

    stats = ReplayStats()
    rx_file = None
    tx_file = None
    rx_channel = "rx"
    tx_channel = "tx"
    epoch = EpochClock()
    if rx_out_path:
        from pathlib import Path
        p = Path(rx_out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        rx_file = p.open("w")
    if tx_out_path:
        from pathlib import Path
        p = Path(tx_out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tx_file = p.open("w")
    last_status_raw: Optional[bytes] = None
    hrt = _enable_high_res_timer()

    def handle_tx(cid: int, data: bytes, extended: bool = False) -> None:
        if tx_file is not None:
            tx_file.write(format_candump(epoch.time(), cid, data, extended, tx_channel) + "\n")

    def handle_rx(msg) -> None:
        nonlocal last_status_raw
        stats.rx += 1
        cid = msg.arbitration_id
        stats.rx_ids[cid] = stats.rx_ids.get(cid, 0) + 1
        data = bytes(msg.data)
        if rx_file is not None:
            rx_file.write(format_candump(epoch.time(), cid, data, bool(msg.is_extended_id), rx_channel) + "\n")
        if cid == status_id and len(data) == 8 and not msg.is_extended_id:
            if data != last_status_raw:
                last_status_raw = data
                st = decode_steer_status(data)
                st["t"] = now() - t_start
                stats.status_updates += 1
                stats.last_status = st
                out(f"[{st['t']:7.2f}s] {format_status_line(st)}")
                if status_callback is not None:
                    status_callback(st["t"], st)

    def send_neutral(n: int = 3) -> None:
        nonlocal steer_counter
        for _ in range(n):
            data = build_lkas(0.0, steer_counter, lka_active=False, max_torque_nm=0.0)
            try:
                bus.send(can.Message(
                    arbitration_id=steer_id,
                    data=data,
                    is_extended_id=False,
                ))
                handle_tx(steer_id, data)
                stats.sent_steer += 1
            except Exception:
                pass
            steer_counter = (steer_counter + 1) & 0x0F

    def send_steer(ev_t: float) -> None:
        nonlocal steer_counter
        angle, torque, active = steer.state(ev_t)
        data = build_lkas(angle, steer_counter, lka_active=active, max_torque_nm=torque)
        bus.send(can.Message(arbitration_id=steer_id, data=data, is_extended_id=False))
        handle_tx(steer_id, data)
        stats.sent_steer += 1
        if active:
            stats.sent_steer_active += 1
            stats.max_angle_cmd_deg = max(stats.max_angle_cmd_deg, abs(angle))
            stats.max_torque_cmd_nm = max(stats.max_torque_cmd_nm, torque)
        steer_counter = (steer_counter + 1) & 0x0F

    next_log_idx = 0
    loop_base = 0.0
    steer_counter = 0
    next_steer_idx = 0
    steer_period = (1.0 / steer_hz) if steer is not None else 0.0
    t_start = now()

    try:
        while True:
            if stop_event is not None and stop_event.is_set():
                stats.interrupted = True
                break
            now_t = now() - t_start
            if end_t is not None and now_t >= end_t:
                break

            t_log: Optional[float] = None
            if log_frames:
                if next_log_idx >= len(log_frames):
                    if loop:
                        loop_base += loop_period
                        next_log_idx = 0
                if next_log_idx < len(log_frames):
                    t_log = loop_base + log_frames[next_log_idx].t / speed

            t_steer: Optional[float] = None
            if steer is not None:
                t_steer = next_steer_idx * steer_period
                if end_t is not None and t_steer >= end_t:
                    t_steer = None

            if t_log is None and t_steer is None:
                if end_t is not None:
                    _pump_rx(bus, handle_rx, t_start + end_t)
                break

            if t_log is not None and (t_steer is None or t_log <= t_steer):
                ev_t, kind = t_log, "log"
            else:
                ev_t, kind = t_steer, "steer"

            target = t_start + ev_t
            _pump_rx(bus, handle_rx, target)
            lag_ms = max(0.0, (now() - target) * 1000.0)
            if lag_ms > stats.max_lag_ms:
                stats.max_lag_ms = lag_ms

            if kind == "log":
                fr = log_frames[next_log_idx]
                next_log_idx += 1
                if fr.arb_id in drop:
                    stats.dropped_log += 1
                else:
                    bus.send(can.Message(arbitration_id=fr.arb_id, data=fr.data,
                                         is_extended_id=fr.extended))
                    handle_tx(fr.arb_id, fr.data, fr.extended)
                    stats.sent_log += 1
            else:
                send_steer(ev_t)
                next_steer_idx += 1
    except KeyboardInterrupt:
        stats.interrupted = True
    finally:
        if stats.sent_steer > 0:
            send_neutral(3)
        stats.elapsed_s = now() - t_start
        if rx_file is not None:
            rx_file.close()
        if tx_file is not None:
            tx_file.close()
        _disable_high_res_timer(hrt)

    return stats


def replay_summary(stats: ReplayStats) -> str:
    parts = [
        f"elapsed={stats.elapsed_s:.2f}s",
        f"sent_logged={stats.sent_log}",
        f"sent_steer={stats.sent_steer} (active={stats.sent_steer_active}, "
        f"peak={stats.max_angle_cmd_deg:.2f}deg/{stats.max_torque_cmd_nm:.2f}Nm)",
        f"dropped_logged={stats.dropped_log}",
        f"rx={stats.rx}",
        f"status_updates={stats.status_updates}",
        f"max_lag={stats.max_lag_ms:.1f}ms",
    ]
    if stats.interrupted:
        parts.append("interrupted=1")
    return " ".join(parts)
