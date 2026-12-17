"""Gamepad-driven LKAS steering for the Nissan Z EPS proof of concept.

The controller (Xbox Series X / any SDL2 joystick) only sets a target steering
angle; the existing Nissan 0x169 LKAS frame builder and safety limits do the
rest. Hold the deadman button (default LB / button 4) to allow steering; release
it and the very next frame is neutral. Left-stick X maps through a deadzone to
+/- max angle, and the commanded angle slews at a bounded deg/s rate.
"""
from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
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
from .replay import (
    MAX_STEER_RATE_DEG_S,
    _disable_high_res_timer,
    _enable_high_res_timer,
    format_status_line,
)


class GamepadError(RuntimeError):
    pass


class SteerController:
    """Pure steering-command state machine (unit-testable without pygame)."""

    def __init__(self, max_angle_deg: float = 30.0, torque_nm: float = 0.3,
                 rate_deg_s: float = 10.0, deadzone: float = 0.08,
                 invert: bool = False):
        if not 0.0 < max_angle_deg <= MAX_ABS_ANGLE_DEG:
            raise ValueError(f"max angle must be in (0, {MAX_ABS_ANGLE_DEG:g}] deg")
        if not 0.0 <= torque_nm <= MAX_TORQUE_NM:
            raise ValueError(f"torque must be in 0..{MAX_TORQUE_NM:g} Nm")
        if not 0.0 < rate_deg_s <= MAX_STEER_RATE_DEG_S:
            raise ValueError(f"rate must be in (0, {MAX_STEER_RATE_DEG_S:g}] deg/s")
        if not 0.0 <= deadzone < 1.0:
            raise ValueError("deadzone must be in [0, 1)")
        self.max_angle_deg = float(max_angle_deg)
        self.torque_nm = float(torque_nm)
        self.rate_deg_s = float(rate_deg_s)
        self.deadzone = float(deadzone)
        self.invert = bool(invert)
        self.angle_deg = 0.0

    def reset(self) -> None:
        self.angle_deg = 0.0

    def target_from_stick(self, stick: float) -> float:
        x = -float(stick) if self.invert else float(stick)
        x = max(-1.0, min(1.0, x))
        mag = abs(x)
        if mag < self.deadzone:
            return 0.0
        scaled = (mag - self.deadzone) / (1.0 - self.deadzone)
        scaled = max(0.0, min(1.0, scaled))
        return self.max_angle_deg * scaled * (1.0 if x >= 0 else -1.0)

    def update(self, stick: float, enabled: bool, dt: float) -> tuple[float, float, bool]:
        """Return (angle_deg, max_torque_nm, lka_active)."""
        if not enabled:
            # Deadman released: immediate neutral, no slew-down.
            self.angle_deg = 0.0
            return 0.0, 0.0, False
        target = self.target_from_stick(stick)
        if dt < 0.0:
            dt = 0.0
        max_step = self.rate_deg_s * dt
        delta = target - self.angle_deg
        if abs(delta) <= max_step:
            self.angle_deg = target
        elif max_step > 0.0:
            self.angle_deg += max_step if delta > 0 else -max_step
        active = abs(self.angle_deg) >= 0.05 or abs(target) >= 0.05
        if not active:
            self.angle_deg = 0.0
            return 0.0, 0.0, False
        return self.angle_deg, self.torque_nm, True


# ----------------------------------------------------------------- gamepad

def _import_pygame():
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    import pygame
    return pygame


class Gamepad:
    """SDL2/pygame joystick wrapper (Xbox Series X controller on Windows)."""

    def __init__(self, index: int = 0, axis: int = 0, deadman_button: int = 4,
                 quit_button: int = 1):
        try:
            pygame = _import_pygame()
        except Exception as e:
            raise GamepadError(
                "pygame is not installed; run zbench.cmd (Windows) to install it, "
                "or `pip install pygame` in your Python environment"
            ) from e
        self._pygame = pygame
        self.index = int(index)
        self.axis = int(axis)
        self.deadman_button = int(deadman_button)
        self.quit_button = int(quit_button)
        pygame.joystick.init()
        count = pygame.joystick.get_count()
        if count == 0:
            raise GamepadError(
                "no gamepad detected. Connect the Xbox controller, press a button to wake it, "
                "and check Windows shows it under Bluetooth & devices > Controllers."
            )
        if not 0 <= self.index < count:
            raise GamepadError(f"gamepad index {self.index} out of range (found {count})")
        self._joy = pygame.joystick.Joystick(self.index)
        self._joy.init()
        self.name = self._joy.get_name()
        self.num_axes = self._joy.get_numaxes()
        self.num_buttons = self._joy.get_numbuttons()
        self.num_hats = self._joy.get_numhats()
        if not 0 <= self.axis < self.num_axes:
            raise GamepadError(f"axis {self.axis} not present (controller has {self.num_axes} axes)")
        if not 0 <= self.deadman_button < self.num_buttons:
            raise GamepadError(
                f"deadman button {self.deadman_button} not present "
                f"(controller has {self.num_buttons} buttons; try --deadman-button 4 for LB)"
            )

    def describe(self) -> dict:
        return {
            "name": self.name,
            "index": self.index,
            "axes": self.num_axes,
            "buttons": self.num_buttons,
            "hats": self.num_hats,
            "axis": self.axis,
            "deadman_button": self.deadman_button,
            "quit_button": self.quit_button,
        }

    def poll(self) -> tuple[float, bool, bool]:
        self._pygame.event.pump()
        try:
            if not self._joy.get_init():
                raise GamepadError("gamepad disconnected")
            stick = float(self._joy.get_axis(self.axis))
            deadman = bool(self._joy.get_button(self.deadman_button))
            quit_req = bool(self._joy.get_button(self.quit_button))
            return stick, deadman, quit_req
        except GamepadError:
            raise
        except Exception as e:
            raise GamepadError(f"gamepad read failed: {e}") from e


def list_gamepads() -> list[dict]:
    try:
        pygame = _import_pygame()
    except Exception:
        return []
    try:
        pygame.joystick.init()
        out = []
        for i in range(pygame.joystick.get_count()):
            j = pygame.joystick.Joystick(i)
            j.init()
            out.append({"index": i, "name": j.get_name(),
                        "axes": j.get_numaxes(), "buttons": j.get_numbuttons()})
        return out
    except Exception:
        return []


def probe_gamepad(index: int = 0, seconds: float = 10.0, out: Callable[[str], None] = print) -> int:
    pad = Gamepad(index=index)
    out(f"gamepad {index}: {pad.name}  axes={pad.num_axes} buttons={pad.num_buttons} hats={pad.num_hats}")
    out("move sticks / press buttons; live values every 0.2s (Ctrl-C to stop)...")
    t0 = now()
    last = 0.0
    try:
        while seconds is None or seconds <= 0 or now() - t0 < seconds:
            pad._pygame.event.pump()
            t = now() - t0
            if t - last >= 0.2:
                last = t
                axes = [round(pad._joy.get_axis(i), 2) for i in range(pad.num_axes)]
                pressed = [i for i in range(pad.num_buttons) if pad._joy.get_button(i)]
                out(f"{t:5.1f}s axes={axes} buttons={pressed}")
            time.sleep(0.01)
    except KeyboardInterrupt:
        pass
    return 0


# ----------------------------------------------------------------- run drive

@dataclass
class DriveStats:
    elapsed_s: float = 0.0
    sent_steer: int = 0
    sent_steer_active: int = 0
    sent_log: int = 0
    dropped_log: int = 0
    max_angle_cmd_deg: float = 0.0
    max_torque_cmd_nm: float = 0.0
    rx: int = 0
    rx_ids: dict = field(default_factory=dict)
    status_updates: int = 0
    last_status: Optional[dict] = None
    max_lag_ms: float = 0.0
    interrupted: bool = False
    gamepad: str = ""


def _pump_rx_until(bus, handle_rx: Callable, deadline_abs: float, stop_event=None) -> None:
    while True:
        if stop_event is not None and stop_event.is_set():
            return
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
            time.sleep(min(rem - 0.001, 0.002))
        elif rem > 0.0005:
            time.sleep(rem - 0.0005)
        else:
            while now() < deadline_abs:
                pass
            return


def run_drive(
    bus,
    gamepad,
    controller: SteerController,
    *,
    log_frames: Optional[list[LogFrame]] = None,
    loop: bool = False,
    replay_speed: float = 1.0,
    duration: Optional[float] = None,
    steer_id: int = LKAS_ID,
    steer_hz: float = 100.0,
    status_id: int = STEER_TORQUE_SENSOR_ID,
    rx_out_path: Optional[str] = None,
    out: Callable[[str], None] = print,
    stop_event=None,
    telemetry_interval: float = 0.25,
) -> DriveStats:
    """Stream 0x169 from live gamepad input while (optionally) replaying a log.

    Runs until duration, gamepad quit button, stop_event, or Ctrl-C. Always
    sends neutral LKAS frames in the finally block.
    """
    if steer_hz <= 0:
        raise ValueError("steer_hz must be > 0")
    if replay_speed <= 0:
        raise ValueError("replay_speed must be > 0")
    frames = sorted(log_frames or [], key=lambda f: f.t)
    if frames:
        t0_log = frames[0].t
        if t0_log != 0.0:
            frames = [LogFrame(f.t - t0_log, f.arb_id, f.data, f.extended) for f in frames]

    log_span = max((f.t for f in frames), default=0.0)
    loop_period = max(log_span / replay_speed, 0.01) if frames else 0.0
    steer_period = 1.0 / steer_hz

    stats = DriveStats(gamepad=getattr(gamepad, "name", type(gamepad).__name__))
    rx_file = None
    if rx_out_path:
        p = Path(rx_out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        rx_file = p.open("w")
    epoch = EpochClock()
    last_status_raw: Optional[bytes] = None
    last_telem = -1e9
    last_cmd = (0.0, 0.0, False)
    steer_counter = 0
    next_steer_idx = 0
    next_log_idx = 0
    loop_base = 0.0
    log_done = not frames
    last_ctrl_t = 0.0
    last_stick = 0.0
    last_armed = False
    last_quit = False
    t_start = now()
    hrt = _enable_high_res_timer()

    def handle_rx(msg) -> None:
        nonlocal last_status_raw, last_telem
        stats.rx += 1
        cid = msg.arbitration_id
        stats.rx_ids[cid] = stats.rx_ids.get(cid, 0) + 1
        data = bytes(msg.data)
        if rx_file is not None:
            rx_file.write(format_candump(epoch.time(), cid, data,
                                         bool(msg.is_extended_id), "rx") + "\n")
        if cid == status_id and len(data) == 8 and not msg.is_extended_id:
            t = now() - t_start
            if data != last_status_raw:
                last_status_raw = data
                st = decode_steer_status(data)
                st["t"] = t
                stats.status_updates += 1
                stats.last_status = st
            if stats.last_status is not None and t - last_telem >= telemetry_interval:
                last_telem = t
                angle, torque, active = last_cmd
                out(f"[{t:6.2f}s] cmd={angle:+6.1f}deg/{torque:.2f}Nm active={int(active)} "
                    f"stick={last_stick:+.2f} armed={int(last_armed)} | "
                    f"{format_status_line(stats.last_status)}")

    def send_neutral(n: int = 3) -> None:
        nonlocal steer_counter
        for _ in range(n):
            try:
                bus.send(can.Message(
                    arbitration_id=steer_id,
                    data=build_lkas(0.0, steer_counter, lka_active=False, max_torque_nm=0.0),
                    is_extended_id=False,
                ))
            except Exception:
                pass
            steer_counter = (steer_counter + 1) & 0x0F

    try:
        while True:
            if stop_event is not None and stop_event.is_set():
                stats.interrupted = True
                break
            now_t = now() - t_start
            if duration is not None and now_t >= duration:
                break

            # next steer event time
            t_steer = next_steer_idx * steer_period
            if duration is not None and t_steer >= duration:
                t_steer = None

            # next log event time
            t_log = None
            if not log_done:
                if next_log_idx >= len(frames):
                    if loop:
                        loop_base += loop_period
                        next_log_idx = 0
                    else:
                        log_done = True
                if next_log_idx < len(frames):
                    t_log = loop_base + frames[next_log_idx].t / replay_speed

            if t_steer is None and t_log is None:
                if duration is not None:
                    _pump_rx_until(bus, handle_rx, t_start + duration, stop_event)
                break

            if t_log is not None and (t_steer is None or t_log <= t_steer):
                ev_t, kind = t_log, "log"
            else:
                ev_t, kind = t_steer, "steer"

            target = t_start + ev_t
            _pump_rx_until(bus, handle_rx, target, stop_event)
            if stop_event is not None and stop_event.is_set():
                stats.interrupted = True
                break
            lag_ms = max(0.0, (now() - target) * 1000.0)
            if lag_ms > stats.max_lag_ms:
                stats.max_lag_ms = lag_ms

            if kind == "log":
                fr = frames[next_log_idx]
                next_log_idx += 1
                if fr.arb_id == steer_id:
                    stats.dropped_log += 1
                else:
                    bus.send(can.Message(arbitration_id=fr.arb_id, data=fr.data,
                                         is_extended_id=fr.extended))
                    stats.sent_log += 1
            else:
                # Poll the controller at the steer tick. If the stick moved
                # mid-tick the next 10 ms tick catches it.
                try:
                    stick, armed, quit_req = gamepad.poll()
                except Exception:
                    # Disconnect/read error: drop to neutral and stop safely.
                    last_stick, last_armed, last_quit = 0.0, False, True
                    raise
                last_stick, last_armed, last_quit = stick, armed, quit_req
                if quit_req:
                    break
                dt = ev_t - last_ctrl_t if last_ctrl_t > 0 else steer_period
                last_ctrl_t = ev_t
                angle, torque, active = controller.update(stick, armed, dt)
                data = build_lkas(angle, steer_counter, lka_active=active,
                                  max_torque_nm=torque)
                bus.send(can.Message(arbitration_id=steer_id, data=data,
                                     is_extended_id=False))
                stats.sent_steer += 1
                last_cmd = (angle, torque, active)
                if active:
                    stats.sent_steer_active += 1
                    stats.max_angle_cmd_deg = max(stats.max_angle_cmd_deg, abs(angle))
                    stats.max_torque_cmd_nm = max(stats.max_torque_cmd_nm, torque)
                steer_counter = (steer_counter + 1) & 0x0F
                next_steer_idx += 1

                if telemetry_interval and (ev_t - last_telem >= telemetry_interval):
                    last_telem = ev_t
                    if stats.last_status is not None:
                        out(f"[{ev_t:6.2f}s] cmd={angle:+6.1f}deg/{torque:.2f}Nm "
                            f"active={int(active)} stick={last_stick:+.2f} armed={int(last_armed)} | "
                            f"{format_status_line(stats.last_status)}")
                    else:
                        out(f"[{ev_t:6.2f}s] cmd={angle:+6.1f}deg/{torque:.2f}Nm "
                            f"active={int(active)} stick={last_stick:+.2f} armed={int(last_armed)} "
                            f"(no 0x{status_id:03X} status yet)")
    except KeyboardInterrupt:
        stats.interrupted = True
    finally:
        send_neutral(3)
        stats.elapsed_s = now() - t_start
        if rx_file is not None:
            rx_file.close()
        _disable_high_res_timer(hrt)
    return stats


def drive_summary(stats: DriveStats) -> str:
    parts = [
        f"elapsed={stats.elapsed_s:.2f}s",
        f"sent_steer={stats.sent_steer} (active={stats.sent_steer_active}, "
        f"peak={stats.max_angle_cmd_deg:.2f}deg/{stats.max_torque_cmd_nm:.2f}Nm)",
        f"sent_logged={stats.sent_log}",
        f"dropped_logged={stats.dropped_log}",
        f"rx={stats.rx}",
        f"status_updates={stats.status_updates}",
        f"max_lag={stats.max_lag_ms:.1f}ms",
    ]
    if stats.interrupted:
        parts.append("interrupted=1")
    return " ".join(parts)
