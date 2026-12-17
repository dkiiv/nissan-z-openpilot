"""CAN log readers/writers and simple analysis for zbench.

Supported inputs:
  * candump log format:  (1700000000.123456) can0 169#7FEE00801480105A
                         (1700000000.123456) can0 169 [8] 7F EE 00 80 14 80 10 5A
  * Vector ASC:          0.123456 1  169  Rx  d 8 7F EE 00 80 14 80 10 5A
  * CSV:                 simple (timestamp,id,data_hex) or SavvyCAN style
                         (Time Stamp,ID,Extended,Dir,Bus,LEN,D1..D8)

Output: candump log format (what Capture writes and Replay reads back).
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from lkas_frame import (
    LKAS_ID,
    STEER_TORQUE_SENSOR_ID,
    decode_lkas,
    decode_steer_status,
    looks_like_lkas,
)


@dataclass(frozen=True)
class LogFrame:
    t: float              # seconds, relative to first frame after read_log()
    arb_id: int
    data: bytes
    extended: bool = False

    @property
    def dlc(self) -> int:
        return len(self.data)

    def hex(self) -> str:
        return self.data.hex().upper()


_CANDUMP_HASH = re.compile(
    r"^\((?P<t>\d+(?:\.\d+)?)\)\s+\S+\s+(?P<id>[0-9A-Fa-f]+)#(?P<data>[0-9A-Fa-f]*)\s*$"
)
_CANDUMP_BRACKET = re.compile(
    r"^\((?P<t>\d+(?:\.\d+)?)\)\s+\S+\s+(?P<id>[0-9A-Fa-f]+)\s+\[(?P<dlc>\d+)\]\s*(?P<data>(?:[0-9A-Fa-f]{2}\s*)*)\s*$"
)
_ASC = re.compile(
    r"^\s*(?P<t>\d+(?:\.\d+)?)\s+\S+\s+(?P<id>[0-9A-Fa-f]+)(?P<ext>x)?\s+(?:Rx|Tx)\s+d\s+(?P<dlc>\d+)(?:\s+(?P<data>.*))?$",
    re.IGNORECASE,
)
_HEXBYTES = re.compile(r"^[0-9A-Fa-f\s]*$")


def _parse_hex_data(s: str) -> bytes | None:
    s = (s or "").strip().replace(" ", "")
    if s == "":
        return b""
    if len(s) % 2:
        return None
    try:
        return bytes.fromhex(s)
    except ValueError:
        return None


def _id_extended(id_token: str) -> bool:
    # candump prints standard IDs in 3 hex digits and extended in 8
    return len(id_token) > 3


def parse_candump(lines: Iterable[str]) -> list[LogFrame]:
    frames: list[LogFrame] = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _CANDUMP_HASH.match(line) or _CANDUMP_BRACKET.match(line)
        if not m:
            continue
        idtok = m.group("id")
        if m.re is _CANDUMP_HASH and m.group("data").upper().startswith("R"):
            continue  # remote frame
        data = _parse_hex_data(m.group("data"))
        if data is None or len(data) > 8:
            continue
        frames.append(LogFrame(float(m.group("t")), int(idtok, 16), data, _id_extended(idtok)))
    return frames


def parse_asc(lines: Iterable[str]) -> list[LogFrame]:
    frames: list[LogFrame] = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        m = _ASC.match(line)
        if not m:
            continue
        data = _parse_hex_data(m.group("data") or "")
        if data is None or len(data) > 8:
            continue
        idtok = m.group("id")
        frames.append(LogFrame(float(m.group("t")), int(idtok, 16), data, bool(m.group("ext")) or _id_extended(idtok)))
    return frames


def parse_csv(lines: Iterable[str]) -> list[LogFrame]:
    rows = list(csv.reader(io.StringIO("\n".join(lines))))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return []

    header = [c.strip().lower() for c in rows[0]]
    has_header = any(re.search(r"[a-z]", c) for c in header)
    if not has_header:
        # bare: time,id,data
        data_rows = rows
        idx_t, idx_id, idx_data, idx_len, idx_ext = 0, 1, 2, None, None
        didx: list[int] = []
    else:
        data_rows = rows[1:]

        def find(*names):
            for i, h in enumerate(header):
                if h in names:
                    return i
            return None

        idx_t = find("time", "timestamp", "time stamp", "time_stamp", "t")
        if idx_t is None:
            idx_t = 0
        idx_id = find("id", "arbitration_id", "can_id", "canid")
        if idx_id is None:
            idx_id = 1
        idx_len = find("len", "dlc", "length")
        idx_ext = find("extended", "ext")
        idx_data = find("data", "payload", "frame")
        didx = [i for i, h in enumerate(header) if re.fullmatch(r"d[1-8]|b[0-7]", h)]
        if didx:
            didx.sort(key=lambda i: int(re.sub(r"\D", "", header[i])))

    frames: list[LogFrame] = []
    for r in data_rows:
        if len(r) <= max(idx_t, idx_id):
            continue
        try:
            t = float(r[idx_t].strip())
        except ValueError:
            continue
        idtok = r[idx_id].strip().lower().replace("0x", "")
        try:
            arb = int(idtok, 16)
        except ValueError:
            continue
        if idx_data is not None and idx_data < len(r) and r[idx_data].strip():
            data = _parse_hex_data(r[idx_data].replace("0x", ""))
        elif didx:
            raw = "".join(r[i].strip().replace("0x", "") for i in didx if i < len(r) and r[i].strip())
            data = _parse_hex_data(raw)
        else:
            data = None
        if data is None or len(data) > 8:
            continue
        if idx_len is not None and idx_len < len(r):
            try:
                n = int(r[idx_len])
                if 0 <= n <= len(data):
                    data = data[:n]
            except ValueError:
                pass
        ext = _id_extended(idtok)
        if idx_ext is not None and idx_ext < len(r):
            ext = r[idx_ext].strip().lower() not in ("0", "false", "no", "")
        frames.append(LogFrame(t, arb, data, ext))
    return frames


def read_log(path: str | Path) -> list[LogFrame]:
    """Read a log and return frames with timestamps normalised to start at 0."""
    p = Path(path)
    text = p.read_text(errors="replace")
    lines = text.splitlines()
    suffix = p.suffix.lower()
    frames: list[LogFrame] = []
    if suffix == ".asc":
        frames = parse_asc(lines)
    elif suffix == ".csv":
        frames = parse_csv(lines)
    else:
        frames = parse_candump(lines)
        if not frames:
            frames = parse_asc(lines)
        if not frames and "," in text[:2000]:
            frames = parse_csv(lines)
    if not frames:
        raise ValueError(f"no CAN frames parsed from {path}")
    frames.sort(key=lambda f: f.t)
    t0 = frames[0].t
    return [LogFrame(f.t - t0, f.arb_id, f.data, f.extended) for f in frames]


def format_candump(t: float, arb_id: int, data: bytes, extended: bool = False, channel: str = "can0") -> str:
    idtxt = f"{arb_id:08X}" if extended else f"{arb_id:03X}"
    return f"({t:.6f}) {channel} {idtxt}#{bytes(data).hex().upper()}"


def write_candump(path: str | Path, frames: Iterable[LogFrame], channel: str = "can0") -> int:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with p.open("w") as f:
        for fr in frames:
            f.write(format_candump(fr.t, fr.arb_id, fr.data, fr.extended, channel) + "\n")
            n += 1
    return n


def write_meta(log_path: str | Path, meta: dict) -> Path:
    p = Path(str(log_path) + ".meta.json")
    p.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    return p


def summarize(frames: list[LogFrame]) -> list[dict]:
    """Per-ID statistics: count, rate, period, jitter, byte variability, LKAS shape."""
    by_id: dict[tuple[int, bool], list[LogFrame]] = {}
    for f in frames:
        by_id.setdefault((f.arb_id, f.extended), []).append(f)

    out = []
    for (arb_id, ext), fs in sorted(by_id.items()):
        fs.sort(key=lambda x: x.t)
        n = len(fs)
        span = fs[-1].t - fs[0].t if n > 1 else 0.0
        gaps = [b.t - a.t for a, b in zip(fs, fs[1:])]
        mean_gap = (span / (n - 1)) if n > 1 else float("nan")
        hz = (1.0 / mean_gap) if n > 1 and mean_gap > 0 else float("nan")
        jitter = 0.0
        if gaps:
            mg = sum(gaps) / len(gaps)
            jitter = max(abs(g - mg) for g in gaps) * 1000.0
        max_dlc = max(len(x.data) for x in fs)
        changed = []
        for i in range(max_dlc):
            vals = {x.data[i] for x in fs if len(x.data) > i}
            if len(vals) > 1:
                changed.append(i)
        lkas_matches = sum(1 for x in fs if looks_like_lkas(x.data)) if not ext else 0
        out.append({
            "id": arb_id,
            "extended": ext,
            "count": n,
            "hz": hz,
            "period_ms": mean_gap * 1000.0 if n > 1 else float("nan"),
            "jitter_ms": jitter,
            "dlc": max_dlc,
            "changed_bytes": changed,
            "last_data": fs[-1].data,
            "first_t": fs[0].t,
            "last_t": fs[-1].t,
            "lkas_shape_matches": lkas_matches,
        })
    return out


def analyze_known(frames: list[LogFrame]) -> dict:
    """Latest decoded values for known Nissan-family IDs present in the log."""
    latest: dict[int, bytes] = {}
    for f in frames:
        latest[f.arb_id] = f.data
    out: dict[str, dict] = {}
    if LKAS_ID in latest and len(latest[LKAS_ID]) == 8:
        out["0x169 LKAS"] = decode_lkas(latest[LKAS_ID])
    if STEER_TORQUE_SENSOR_ID in latest and len(latest[STEER_TORQUE_SENSOR_ID]) == 8:
        out["0x185 STEER_TORQUE_SENSOR"] = decode_steer_status(latest[STEER_TORQUE_SENSOR_ID])
    if 0x285 in latest and len(latest[0x285]) >= 4:
        b = latest[0x285]
        out["0x285 WHEEL_SPEEDS_REAR"] = {
            "wheel_speed_rr_kph": int.from_bytes(b[0:2], "big") * 0.005,
            "wheel_speed_rl_kph": int.from_bytes(b[2:4], "big") * 0.005,
        }
    if 0x30F in latest and len(latest[0x30F]) >= 1:
        out["0x30f CRUISE_STATE"] = {"cruise_enabled": bool(latest[0x30F][0] & 0x08)}
    if 0x002 in latest and len(latest[0x002]) >= 5:
        b = latest[0x002]
        out["0x002 STEER_ANGLE_SENSOR"] = {
            "steer_angle_deg": int.from_bytes(b[0:2], "little", signed=True) * -0.1,
            "counter": b[4] & 0x0F,
        }
    return out
