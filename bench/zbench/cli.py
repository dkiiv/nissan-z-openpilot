"""Command line front end for zbench."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from lkas_frame import LKAS_ID, STEER_TORQUE_SENSOR_ID, decode_lkas
from . import __version__
from .bus import (
    default_channel,
    default_interface,
    describe_environment,
    gs_usb_loopback,
    list_panda_usb_devices,
    normalize_interface,
    open_bus,
)
from .clock import EpochClock
from .drive import (
    Gamepad,
    GamepadError,
    SteerController,
    drive_summary,
    list_gamepads,
    probe_gamepad,
    run_drive,
)
from .logs import (
    LogFrame,
    analyze_known,
    format_candump,
    read_log,
    summarize,
    write_meta,
)
from .racktest import rehearse
from .replay import (
    ReplayStats,
    format_status_line,
    make_profile,
    replay_summary,
    run_replay,
)
from .synthetic import synthetic_frames
from .uds import DEFAULT_RX_ID, DEFAULT_TX_ID, probe, sweep

BENCH_DIR = Path(__file__).resolve().parent.parent
DEFAULT_LOG_DIR = BENCH_DIR / "logs"


def parse_hex_id(s: str) -> int:
    t = s.strip().lower().replace("0x", "")
    try:
        return int(t, 16)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid hex CAN id: {s!r}") from exc


def add_bus_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--interface", default=None,
                   help="bus backend: gs_usb (CANable), panda (comma/grey panda), "
                        "socketcan, virtual (default: gs_usb on Windows, socketcan on Linux)")
    p.add_argument("--channel", default=None,
                   help="channel (gs_usb: 0; panda: CAN bus 0/1/2, default 0; socketcan: can0; virtual: name)")
    p.add_argument("--bitrate", type=int, default=500000, help="CAN bitrate (default 500000)")


def add_steer_args(p: argparse.ArgumentParser, required: bool = False) -> None:
    g = p.add_argument_group("steer injection (Nissan 0x169 LKAS frame)")
    g.add_argument("--angle", type=float, default=None, required=required,
                   help="desired steering angle in degrees (omit = no steer frames)")
    g.add_argument("--torque", type=float, default=0.2,
                   help="max LKAS torque in Nm (default 0.2, safety cap 1.0)")
    g.add_argument("--ramp", type=float, default=None,
                   help="ramp-up seconds (default |angle|/5, min 0.5)")
    g.add_argument("--hold", type=float, default=3.0, help="hold seconds (default 3.0)")
    g.add_argument("--release", type=float, default=None,
                   help="ramp-down seconds (default = ramp)")
    g.add_argument("--delay", type=float, default=0.5,
                   help="delay after start before ramping (default 0.5)")
    g.add_argument("--steer-id", type=parse_hex_id, default=LKAS_ID,
                   help="steer command CAN id (hex, default 169)")
    g.add_argument("--steer-hz", type=float, default=100.0,
                   help="steer frame rate (default 100 Hz)")


def profile_from_args(a, required: bool = False):
    if a.angle is None:
        if required:
            raise SystemExit("--angle is required for this command")
        return None
    try:
        return make_profile(a.angle, torque_nm=a.torque, ramp_s=a.ramp,
                            hold_s=a.hold, release_s=a.release, delay_s=a.delay)
    except ValueError as e:
        raise SystemExit(f"invalid steer profile: {e}")


def print_profile(p, steer_id: int, steer_hz: float) -> None:
    print(
        "Steer profile: angle={:+.2f}deg max_torque={:.2f}Nm ramp={:.2f}s hold={:.2f}s "
        "release={:.2f}s delay={:.2f}s active_end={:.2f}s id=0x{:03X} hz={:g}".format(
            p.angle_deg, p.torque_nm, p.ramp_s, p.hold_s, p.release_s, p.delay_s,
            p.active_end_s, steer_id, steer_hz)
    )


def confirm_tx(a, what: str) -> bool:
    if getattr(a, "dry_run", False) or getattr(a, "yes", False):
        return True
    interface = normalize_interface(getattr(a, "interface", None))
    if interface == "virtual":
        return True
    if not sys.stdin.isatty():
        print("refusing to transmit without --yes (non-interactive stdin)")
        return False
    ans = input(
        f"{what}\nTransmit on interface={interface} channel={a.channel or default_channel(interface)} "
        f"bitrate={a.bitrate}? [y/N] "
    ).strip().lower()
    return ans in ("y", "yes")


def print_summary_table(rows: list[dict]) -> None:
    if not rows:
        print("(no frames)")
        return
    print(f"{'ID':>8} {'ext':>3} {'n':>7} {'Hz':>7} {'per ms':>8} {'jit ms':>8} {'dlc':>3}  last data")
    for r in rows:
        ext = "EXT" if r["extended"] else ""
        hz = f"{r['hz']:.1f}" if r["hz"] == r["hz"] else "-"
        per = f"{r['period_ms']:.1f}" if r["period_ms"] == r["period_ms"] else "-"
        print(f"0x{r['id']:03X} {ext:>3} {r['count']:7d} {hz:>7} {per:>8} {r['jitter_ms']:8.2f} "
              f"{r['dlc']:3d}  {r['last_data'].hex(' ').upper()}")


def _open_from_args(a):
    return open_bus(a.interface, a.channel, a.bitrate)


# ---------------------------------------------------------------- commands

def cmd_info(a) -> int:
    env = describe_environment()
    env["gamepads"] = list_gamepads()
    print(json.dumps(env, indent=2))
    return 0


def cmd_panda_test(a) -> int:
    print("panda USB scan:", json.dumps(list_panda_usb_devices(), indent=2))
    if not a.yes:
        if not sys.stdin.isatty():
            print("refusing panda self-test without --yes (non-interactive stdin)")
            return 2
        ans = input("Open the panda, enable CAN loopback, send one 0x7FF test frame and check the echo? [y/N] ").strip().lower()
        if ans not in ("y", "yes"):
            return 2
    try:
        from .panda import panda_selftest
        res = panda_selftest(channel=a.channel, bitrate=a.bitrate, timeout_s=a.timeout)
    except Exception as e:
        print(f"panda test failed: {e}", file=sys.stderr)
        return 1
    print(json.dumps(res, indent=2))
    return 0 if res.get("echo_ok") and res.get("tx_mode_ok") else 1


def cmd_gamepad_test(a) -> int:
    print("gamepads:", json.dumps(list_gamepads(), indent=2))
    try:
        return probe_gamepad(index=a.gamepad_index, seconds=a.duration)
    except GamepadError as e:
        print(f"gamepad error: {e}", file=sys.stderr)
        return 1


def cmd_loopback(a) -> int:
    if not a.yes:
        if not sys.stdin.isatty():
            print("refusing loopback test without --yes (non-interactive stdin)")
            return 2
        ans = input("Send one loopback test frame (id 0x7FF, payload DE AD BE EF) and check the echo? [y/N] ").strip().lower()
        if ans not in ("y", "yes"):
            return 2
    try:
        res = gs_usb_loopback(bitrate=a.bitrate, timeout_ms=a.timeout)
    except Exception as e:
        print(f"loopback test failed: {e}", file=sys.stderr)
        return 1
    print(json.dumps(res, indent=2))
    return 0 if res.get("echo_ok") else 1


class _LiveStats:
    def __init__(self):
        self.by_id: dict[int, dict] = {}

    def add(self, msg) -> None:
        cid = msg.arbitration_id
        now = time.perf_counter()
        st = self.by_id.get(cid)
        if st is None:
            st = {"n": 0, "first": now, "last": now, "data": b"", "ext": bool(msg.is_extended_id)}
            self.by_id[cid] = st
        st["n"] += 1
        st["last"] = now
        st["data"] = bytes(msg.data)

    def rows(self) -> list[dict]:
        out = []
        for cid, st in sorted(self.by_id.items()):
            span = st["last"] - st["first"]
            hz = (st["n"] - 1) / span if st["n"] > 1 and span > 0 else float("nan")
            out.append({
                "id": cid, "extended": st["ext"], "count": st["n"], "hz": hz,
                "period_ms": (1000.0 / hz) if hz == hz and hz > 0 else float("nan"),
                "jitter_ms": float("nan"), "dlc": len(st["data"]), "last_data": st["data"],
            })
        return out


def cmd_monitor(a) -> int:
    bus = _open_from_args(a)
    live = _LiveStats()
    t0 = time.perf_counter()
    last_draw = 0.0
    live_view = sys.stdout.isatty() and not a.no_clear
    print(f"monitoring interface={a.interface or default_interface()} "
          f"channel={a.channel or default_channel(a.interface or default_interface())} "
          f"bitrate={a.bitrate}" + (f" for {a.duration:g}s" if a.duration else "") + " ...")
    try:
        while True:
            now = time.perf_counter()
            if a.duration is not None and now - t0 >= a.duration:
                break
            msg = bus.recv(timeout=0.1)
            if msg is not None:
                live.add(msg)
            now = time.perf_counter()
            if live_view and now - last_draw >= a.interval:
                last_draw = now
                sys.stdout.write("\x1b[2J\x1b[H")
                sys.stdout.write(f"zbench monitor  {now - t0:6.1f}s  (Ctrl-C to stop)\n\n")
                print_summary_table(live.rows())
                sys.stdout.flush()
    except KeyboardInterrupt:
        pass
    finally:
        bus.shutdown()
    print()
    print(f"--- monitor summary ({time.perf_counter() - t0:.1f}s) ---")
    print_summary_table(live.rows())
    return 0


def cmd_capture(a) -> int:
    out_path = Path(a.out) if a.out else DEFAULT_LOG_DIR / time.strftime("z_eps_%Y%m%d_%H%M%S.log")
    out_path = out_path.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    bus = _open_from_args(a)
    live = _LiveStats()
    start_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    t0 = time.perf_counter()
    epoch = EpochClock()
    print(f"capturing interface={a.interface or default_interface()} "
          f"channel={a.channel or default_channel(a.interface or default_interface())} "
          f"bitrate={a.bitrate} -> {out_path}"
          + (f" for {a.duration:g}s" if a.duration else " (Ctrl-C to stop)"))
    n = 0
    try:
        with out_path.open("w") as f:
            last_flush = time.perf_counter()
            while True:
                if a.duration is not None and time.perf_counter() - t0 >= a.duration:
                    break
                msg = bus.recv(timeout=0.1)
                if msg is None:
                    continue
                f.write(format_candump(epoch.time(), msg.arbitration_id, bytes(msg.data),
                                       bool(msg.is_extended_id), "can0") + "\n")
                live.add(msg)
                n += 1
                if time.perf_counter() - last_flush > 1.0:
                    f.flush()
                    last_flush = time.perf_counter()
            f.flush()
    except KeyboardInterrupt:
        pass
    finally:
        bus.shutdown()
    elapsed = time.perf_counter() - t0
    rows = live.rows()
    meta = {
        "tool": "zbench", "version": __version__, "start_utc": start_utc,
        "duration_s": round(elapsed, 3), "frames": n,
        "interface": a.interface or default_interface(),
        "channel": str(a.channel if a.channel is not None else default_channel(a.interface or default_interface())),
        "bitrate": a.bitrate,
        "ids": [f"0x{r['id']:03X}" for r in rows],
    }
    write_meta(out_path, meta)
    print(f"captured {n} frames in {elapsed:.2f}s ({elapsed and n / elapsed:.1f} fps) -> {out_path}")
    print_summary_table(rows)
    return 0


def cmd_analyze(a) -> int:
    frames = read_log(a.log)
    rows = summarize(frames)
    print(f"log: {a.log}  frames={len(frames)}  ids={len(rows)}  "
          f"duration={frames[-1].t:.3f}s")
    if a.json:
        out = []
        for r in rows:
            r2 = dict(r)
            r2["id"] = f"0x{r['id']:03X}"
            r2["last_data"] = r["last_data"].hex(" ").upper()
            out.append(r2)
        print(json.dumps({"frames": len(frames), "ids": out, "known": analyze_known(frames)}, indent=2))
        return 0
    print()
    print_summary_table(rows)
    known = analyze_known(frames)
    if known:
        print("\nknown Nissan frames (latest decode):")
        for k, v in known.items():
            print(f"  {k}: {json.dumps(v)}")

    cands = [r for r in rows if r["lkas_shape_matches"] > 0]
    print("\nLKAS-shape scan (byte3=0x80, byte5=0x80, CRC-8/J1850 valid, angle near neutral):")
    if not cands:
        print("  no 0x169-shaped frames found")
    for r in cands:
        fs = [f for f in frames if f.arb_id == r["id"]]
        sample = next((f.data for f in fs if len(f.data) == 8), b"")
        dec = decode_lkas(sample) if len(sample) == 8 else {}
        print(f"  candidate 0x{r['id']:03X}: {r['count']} matching frames, {r['hz']:.1f} Hz, "
              f"latest={sample.hex(' ').upper()} angle={dec.get('desired_angle_deg', float('nan')):+.2f}deg "
              f"lka_active={dec.get('lka_active')} counter={dec.get('counter')}"
              + ("  <-- expected 0x169" if r["id"] == LKAS_ID else "  <-- NON-0x169 candidate"))
    return 0


def cmd_replay(a) -> int:
    frames = read_log(a.log)
    profile = profile_from_args(a)
    rows = summarize(frames)
    span = frames[-1].t
    drop_extra = [parse_hex_id(x) if isinstance(x, str) else x for x in (a.drop_id or [])]

    print(f"log: {a.log}  frames={len(frames)}  ids={len(rows)}  span={span:.3f}s")
    print(f"replay: loop={a.loop} speed={a.speed:g} duration={a.duration} tail={a.tail:g}s")
    if profile is not None:
        print_profile(profile, a.steer_id, a.steer_hz)
        if not a.keep_logged_steer:
            print(f"logged frames with id 0x{a.steer_id:03X} will be suppressed while injecting")
    else:
        print("steer injection: off (pass --angle to inject the 0x169 LKAS frame)")
    if drop_extra:
        print("additional dropped ids:", ", ".join(f"0x{x:03X}" for x in drop_extra))
    if a.dry_run:
        print("dry run: not opening bus")
        return 0
    if not confirm_tx(a, "replay CAN frames" + (" + inject LKAS" if profile else "")):
        return 2

    bus = _open_from_args(a)
    try:
        stats = run_replay(
            bus, frames, loop=a.loop, speed=a.speed, duration=a.duration,
            steer=profile, steer_id=a.steer_id, steer_hz=a.steer_hz,
            drop_logged_steer=not a.keep_logged_steer, drop_ids=drop_extra,
            status_id=a.status_id, tail_s=a.tail, rx_out_path=a.rx_out,
            tx_out_path=a.tx_out,
        )
    finally:
        bus.shutdown()
    print("replay done:", replay_summary(stats))
    if stats.rx_ids:
        print("rx ids:", " ".join(f"0x{k:03X}={v}" for k, v in sorted(stats.rx_ids.items())))
    if stats.last_status:
        print("last status:", format_status_line(stats.last_status))
    return 0


def cmd_inject(a) -> int:
    profile = profile_from_args(a, required=True)
    print_profile(profile, a.steer_id, a.steer_hz)
    print(f"inject: repeat-forever={a.forever} duration={a.duration} tail={a.tail:g}s")
    if a.dry_run:
        print("dry run: not opening bus")
        return 0
    if not confirm_tx(a, "inject LKAS steering frames"):
        return 2
    bus = _open_from_args(a)
    try:
        stats = run_replay(
            bus, [], loop=False, duration=None if a.forever else a.duration,
            steer=profile, steer_id=a.steer_id, steer_hz=a.steer_hz,
            status_id=a.status_id, tail_s=a.tail, rx_out_path=a.rx_out,
            tx_out_path=a.tx_out,
        )
    finally:
        bus.shutdown()
    print("inject done:", replay_summary(stats))
    if stats.rx_ids:
        print("rx ids:", " ".join(f"0x{k:03X}={v}" for k, v in sorted(stats.rx_ids.items())))
    if stats.last_status:
        print("last status:", format_status_line(stats.last_status))
    return 0


def _parse_id_range(s: str) -> tuple[int, int]:
    a, sep, b = s.partition("-")
    if not sep:
        raise argparse.ArgumentTypeError("--sweep expects START-END in hex, e.g. 740-750")
    return parse_hex_id(a), parse_hex_id(b)


def cmd_baseline(a) -> int:
    if a.speed < 0:
        raise SystemExit("--speed must be >= 0")
    profile = profile_from_args(a)
    frames = synthetic_frames(a.duration, speed_kph=a.speed, profile=profile)
    rows = summarize(frames)
    print(f"synthetic Nissan-family baseline: {len(frames)} frames over {a.duration:g}s, "
          f"speed={a.speed:g} kph, ids={len(rows)}")
    print("  ids:", ", ".join(f"0x{r['id']:03X}" for r in rows))
    if profile is not None:
        print_profile(profile, a.steer_id, a.steer_hz)
    else:
        print("steer injection: off (pass --angle to inject the 0x169 LKAS frame)")
    if a.dry_run:
        print("dry run: not opening bus")
        return 0
    if not confirm_tx(a, "send synthetic Nissan-family baseline"
                      + (" + inject LKAS" if profile else "")):
        return 2
    bus = _open_from_args(a)
    try:
        stats = run_replay(
            bus, frames, duration=a.duration, steer=profile,
            steer_id=a.steer_id, steer_hz=a.steer_hz, status_id=a.status_id,
            tail_s=a.tail, rx_out_path=a.rx_out,
            tx_out_path=a.tx_out,
        )
    finally:
        bus.shutdown()
    print("baseline done:", replay_summary(stats))
    if stats.rx_ids:
        print("rx ids:", " ".join(f"0x{k:03X}={v}" for k, v in sorted(stats.rx_ids.items())))
    if stats.last_status:
        print("last status:", format_status_line(stats.last_status))
    return 0


def cmd_rehearse(a) -> int:
    try:
        profile = make_profile(a.angle, torque_nm=a.torque, ramp_s=a.ramp,
                               hold_s=a.hold, release_s=a.release, delay_s=a.delay)
    except ValueError as e:
        raise SystemExit(f"invalid steer profile: {e}")
    outdir = Path(a.outdir).expanduser().resolve() if a.outdir else (
        DEFAULT_LOG_DIR / time.strftime("rehearse_%Y%m%d_%H%M%S"))
    run_s = max(profile.total_s + 0.5, 1.0)
    print(f"rehearse -> {outdir}")
    print(f"  listen {a.listen:g}s | baseline {a.baseline:g}s @ {a.speed:g} kph | "
          f"steer run {run_s:g}s | UDS 0x{a.tx:03X}->0x{a.rx:03X}")
    print_profile(profile, a.steer_id, a.steer_hz)
    if a.dry_run:
        print("dry run: not opening bus")
        return 0
    if not confirm_tx(a, "run automated bench sequence (listen, UDS, synthetic baseline, LKAS ramp)"):
        return 2
    bus = _open_from_args(a)
    try:
        rehearse(
            bus, outdir, speed_kph=a.speed, listen_s=a.listen, baseline_s=a.baseline,
            steer_profile=profile, steer_id=a.steer_id, steer_hz=a.steer_hz,
            status_id=a.status_id, tx_id=a.tx, rx_id=a.rx, uds_timeout=a.uds_timeout,
            sweep_if_silent=not a.no_sweep,
        )
    finally:
        bus.shutdown()
    return 0


def cmd_drive(a) -> int:
    try:
        controller = SteerController(
            max_angle_deg=a.max_angle, torque_nm=a.torque, rate_deg_s=a.rate,
            deadzone=a.deadzone, invert=a.invert,
        )
    except ValueError as e:
        raise SystemExit(f"invalid drive settings: {e}")
    log_frames = read_log(a.replay) if a.replay else None
    print(f"drive: interface={normalize_interface(a.interface)} "
          f"channel={a.channel if a.channel is not None else default_channel(normalize_interface(a.interface))} "
          f"steer_id=0x{a.steer_id:03X} hz={a.steer_hz:g}")
    print(f"  stick axis {a.axis} -> +/-{a.max_angle:g}deg at <= {a.rate:g} deg/s, "
          f"torque={a.torque:.2f}Nm, deadzone={a.deadzone:g}, invert={a.invert}")
    print(f"  hold deadman button {a.deadman_button} (LB=4) to steer; release = neutral; "
          f"quit button {a.quit_button} (B=1) or Ctrl-C")
    if log_frames:
        print(f"  replay baseline: {a.replay} ({len(log_frames)} frames, "
              f"loop={a.loop}, speed={a.replay_speed:g})")
    else:
        print("  live CAN only (no --replay baseline)")
    if a.dry_run:
        print("dry run: not opening bus or gamepad")
        return 0

    if not confirm_tx(a, "stream LKAS steering from gamepad (deadman-protected)"):
        return 2
    try:
        gamepad = Gamepad(index=a.gamepad_index, axis=a.axis,
                          deadman_button=a.deadman_button, quit_button=a.quit_button)
    except GamepadError as e:
        print(f"gamepad error: {e}", file=sys.stderr)
        return 1
    print(f"gamepad: {gamepad.name} axes={gamepad.num_axes} buttons={gamepad.num_buttons} "
          f"deadman={a.deadman_button} quit={a.quit_button}")

    bus = _open_from_args(a)
    try:
        stats = run_drive(
            bus, gamepad, controller, log_frames=log_frames, loop=a.loop,
            replay_speed=a.replay_speed, duration=a.duration,
            steer_id=a.steer_id, steer_hz=a.steer_hz, status_id=a.status_id,
            rx_out_path=a.rx_out,
        )
    except GamepadError as e:
        print(f"gamepad error during drive: {e} (neutral sent)", file=sys.stderr)
        stats = None
    finally:
        bus.shutdown()
    if stats is not None:
        print("drive done:", drive_summary(stats))
        if stats.rx_ids:
            print("rx ids:", " ".join(f"0x{k:03X}={v}" for k, v in sorted(stats.rx_ids.items())))
        if stats.last_status:
            print("last status:", format_status_line(stats.last_status))
    return 0


def cmd_uds(a) -> int:
    if a.dry_run:
        if a.sweep:
            print(f"dry run: would sweep UDS request ids 0x{a.sweep[0]:03X}..0x{a.sweep[1]:03X}")
        else:
            dids = [parse_hex_id(x) for x in a.did] if a.did else [0xF187, 0xF190, 0xF18A, 0xF195]
            print(f"dry run: would probe UDS 0x{a.tx:03X} -> 0x{a.rx:03X}, dids="
                  + ",".join(f"0x{x:04X}" for x in dids))
        return 0
    if not confirm_tx(a, "send UDS diagnostic requests"):
        return 2
    bus = _open_from_args(a)
    try:
        if a.sweep:
            lo, hi = a.sweep
            sweep(bus, lo, hi, timeout=a.timeout)
        else:
            dids = [parse_hex_id(x) for x in a.did] if a.did else [0xF187, 0xF190, 0xF18A, 0xF195]
            probe(bus, tx_id=a.tx, rx_id=a.rx, timeout=a.timeout, dids=dids,
                  read_dtc=not a.no_dtc, extended_session=not a.no_extended)
    finally:
        bus.shutdown()
    return 0


# ---------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="zbench.py",
        description="Nissan Z (RZ34) EPS bench toolkit: capture, analyze, replay car CAN logs, "
                    "inject 0x169 LKAS steering, UDS probe.")
    ap.add_argument("--version", action="version", version=f"zbench {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info", help="show platform/python-can/libusb/gs_usb/panda/gamepad info")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("loopback", help="gs_usb adapter self-test: send 0x7FF test frame in loopback, check echo")
    p.add_argument("--bitrate", type=int, default=500000)
    p.add_argument("--timeout", type=int, default=500, help="echo timeout ms")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=cmd_loopback)

    p = sub.add_parser("monitor", help="live listen-only ID/rate view (sends nothing)")
    add_bus_args(p)
    p.add_argument("--duration", type=float, default=None, help="seconds (default until Ctrl-C)")
    p.add_argument("--interval", type=float, default=1.0, help="live refresh seconds")
    p.add_argument("--no-clear", action="store_true", help="do not clear the screen")
    p.set_defaults(func=cmd_monitor)

    p = sub.add_parser("capture", help="record all frames to a candump log (+ .meta.json)")
    add_bus_args(p)
    p.add_argument("--out", default=None, help="output .log path (default bench/logs/z_eps_<time>.log)")
    p.add_argument("--duration", type=float, default=None, help="seconds (default until Ctrl-C)")
    p.set_defaults(func=cmd_capture)

    p = sub.add_parser("analyze", help="summarize a log, decode known Nissan IDs, scan for LKAS-shaped frames")
    p.add_argument("log")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("replay", help="replay a log at original timing + optional LKAS injection")
    p.add_argument("log")
    p.add_argument("--loop", action="store_true")
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--duration", type=float, default=None)
    p.add_argument("--tail", type=float, default=0.0, help="seconds to keep listening after the last frame")
    p.add_argument("--keep-logged-steer", action="store_true",
                   help="do not drop logged frames on the steer id")
    p.add_argument("--drop-id", type=parse_hex_id, action="append", default=[],
                   help="drop this logged id (hex, repeatable)")
    p.add_argument("--status-id", type=parse_hex_id, default=STEER_TORQUE_SENSOR_ID,
                   help="decode inbound frames on this id as 0x185 steer status (hex)")
    p.add_argument("--rx-out", default=None, help="also log received frames to this candump file")
    p.add_argument("--tx-out", default=None, help="also log transmitted frames to this candump file")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--yes", action="store_true")
    add_bus_args(p)
    add_steer_args(p)
    p.set_defaults(func=cmd_replay)

    p = sub.add_parser("inject", help="send 0x169 LKAS steer profile with no log replay")
    add_bus_args(p)
    add_steer_args(p, required=True)
    p.add_argument("--duration", type=float, default=None,
                   help="total run seconds (default: profile end + tail)")
    p.add_argument("--tail", type=float, default=0.5)
    p.add_argument("--forever", action="store_true", help="ignore --duration; run until Ctrl-C")
    p.add_argument("--status-id", type=parse_hex_id, default=STEER_TORQUE_SENSOR_ID)
    p.add_argument("--rx-out", default=None)
    p.add_argument("--tx-out", default=None, help="also log transmitted frames to this candump file")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=cmd_inject)

    p = sub.add_parser("baseline", help="send synthetic Nissan-family CAN traffic (guess before a real log), optional LKAS ramp")
    add_bus_args(p)
    add_steer_args(p)
    p.add_argument("--speed", type=float, default=60.0, help="vehicle speed in wheel-speed frames, kph (default 60)")
    p.add_argument("--duration", type=float, default=5.0, help="seconds (default 5)")
    p.add_argument("--tail", type=float, default=0.0)
    p.add_argument("--status-id", type=parse_hex_id, default=STEER_TORQUE_SENSOR_ID)
    p.add_argument("--rx-out", default=None)
    p.add_argument("--tx-out", default=None, help="also log transmitted frames to this candump file")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=cmd_baseline)

    p = sub.add_parser("panda-test", help="comma/grey panda self-test: probe USB, safety mode, CAN loopback echo")
    p.add_argument("--channel", type=int, default=0, help="panda CAN bus number (default 0)")
    p.add_argument("--bitrate", type=int, default=500000)
    p.add_argument("--timeout", type=float, default=0.5, help="echo timeout seconds")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=cmd_panda_test)

    p = sub.add_parser("gamepad-test", help="show connected gamepads and live axes/buttons (no CAN)")
    p.add_argument("--gamepad-index", type=int, default=0)
    p.add_argument("--duration", type=float, default=10.0, help="seconds (default 10, 0 = until Ctrl-C)")
    p.set_defaults(func=cmd_gamepad_test)

    p = sub.add_parser("drive", help="gamepad-controlled LKAS steering: hold deadman (LB) + move left stick")
    add_bus_args(p)
    p.add_argument("--max-angle", type=float, default=30.0, help="full-stick steering angle deg (default 30)")
    p.add_argument("--torque", type=float, default=0.3, help="LKAS max torque Nm (default 0.3, cap 1.0)")
    p.add_argument("--rate", type=float, default=10.0, help="steering slew rate deg/s (default 10, cap 20)")
    p.add_argument("--deadzone", type=float, default=0.08, help="stick deadzone fraction (default 0.08)")
    p.add_argument("--invert", action="store_true", help="invert stick direction")
    p.add_argument("--axis", type=int, default=0, help="stick axis (default 0 = left stick X)")
    p.add_argument("--deadman-button", type=int, default=4, help="enable button (default 4 = LB)")
    p.add_argument("--quit-button", type=int, default=1, help="quit button (default 1 = B)")
    p.add_argument("--gamepad-index", type=int, default=0)
    p.add_argument("--steer-id", type=parse_hex_id, default=LKAS_ID)
    p.add_argument("--steer-hz", type=float, default=100.0)
    p.add_argument("--status-id", type=parse_hex_id, default=STEER_TORQUE_SENSOR_ID)
    p.add_argument("--rx-out", default=None, help="also log received frames to this candump file")
    p.add_argument("--replay", default=None, help="optional baseline log to replay while driving (e.g. bench rack)")
    p.add_argument("--replay-speed", type=float, default=1.0)
    p.add_argument("--loop", action="store_true", help="loop the --replay baseline")
    p.add_argument("--duration", type=float, default=None, help="seconds (default until quit/Ctrl-C)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=cmd_drive)

    p = sub.add_parser("rehearse", help="one-command bench sequence: listen -> UDS -> synthetic baseline -> LKAS ramp -> DTCs")
    add_bus_args(p)
    p.add_argument("--outdir", default=None, help="report/log directory (default bench/logs/rehearse_<time>)")
    p.add_argument("--speed", type=float, default=60.0, help="vehicle speed in synthetic wheel-speed frames, kph")
    p.add_argument("--listen", type=float, default=3.0, help="listen-only seconds")
    p.add_argument("--baseline", type=float, default=3.0, help="baseline seconds")
    p.add_argument("--angle", type=float, default=3.0, help="steer angle deg (default 3)")
    p.add_argument("--torque", type=float, default=0.2, help="max torque Nm (default 0.2)")
    p.add_argument("--ramp", type=float, default=None)
    p.add_argument("--hold", type=float, default=1.0)
    p.add_argument("--release", type=float, default=None)
    p.add_argument("--delay", type=float, default=1.0)
    p.add_argument("--steer-id", type=parse_hex_id, default=LKAS_ID)
    p.add_argument("--steer-hz", type=float, default=100.0)
    p.add_argument("--status-id", type=parse_hex_id, default=STEER_TORQUE_SENSOR_ID)
    p.add_argument("--tx", type=parse_hex_id, default=DEFAULT_TX_ID)
    p.add_argument("--rx", type=parse_hex_id, default=DEFAULT_RX_ID)
    p.add_argument("--uds-timeout", type=float, default=0.5)
    p.add_argument("--no-sweep", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=cmd_rehearse)

    p = sub.add_parser("uds", help="UDS probe / sweep over ISO-TP (0x742->0x762 default)")
    add_bus_args(p)
    p.add_argument("--tx", type=parse_hex_id, default=DEFAULT_TX_ID)
    p.add_argument("--rx", type=parse_hex_id, default=DEFAULT_RX_ID)
    p.add_argument("--timeout", type=float, default=0.5)
    p.add_argument("--did", action="append", default=[], help="DID to read (hex, repeatable)")
    p.add_argument("--no-dtc", action="store_true")
    p.add_argument("--no-extended", action="store_true")
    p.add_argument("--sweep", type=_parse_id_range, default=None, help="request id range START-END (hex)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=cmd_uds)

    return ap


def main(argv=None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\ninterrupted")
        return 130
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
