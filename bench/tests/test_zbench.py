"""Tests for zbench — run with:
    python -m unittest discover -s bench/tests -v
"""
from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

BENCH = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BENCH))

import can  # noqa: E402

from lkas_frame import (  # noqa: E402
    LKAS_ID,
    build_lkas,
    decode_lkas,
    decode_steer_status,
    looks_like_lkas,
    nissan_checksum,
)
from zbench import cli  # noqa: E402
from zbench.bus import default_channel, normalize_interface  # noqa: E402
from zbench.drive import SteerController, drive_summary, run_drive  # noqa: E402
from zbench.logs import LogFrame, analyze_known, read_log, summarize, write_candump  # noqa: E402
from zbench.panda import (  # noqa: E402
    HEALTH_STRUCT_NEW,
    HEALTH_STRUCT_OLD,
    pack_packet_legacy,
    pack_packet_v4,
    parse_packets_legacy,
    parse_packets_v4,
)
from zbench.replay import make_profile, run_replay, validate_profile, SteerProfile  # noqa: E402
from zbench.uds import isotp_request, probe  # noqa: E402


def crc8_j1850_bitwise(data: bytes) -> int:
    """Independent reference implementation (no lookup table)."""
    crc = 0xFF  # init(0x00) ^ xorout(0xFF)
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x1D) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc ^ 0xFF


def make_status_frame(angle_deg=0.0, driver_torque_nm=0.0, lkas_active=False,
                      lkas_torque_raw=0, counter=0, lkas_status=5) -> bytes:
    raw_angle = int(round((1310.0 - angle_deg) * 100.0)) & 0x3FFFF
    raw_driver = int(round((20.47 - driver_torque_nm) * 100.0)) & 0xFFF
    b = bytearray(8)
    b[0] = (raw_driver >> 4) & 0xFF
    b[1] = ((raw_driver & 0x0F) << 4)
    b[2] = (raw_angle >> 10) & 0xFF
    b[3] = (raw_angle >> 2) & 0xFF
    b[4] = ((raw_angle & 0x03) << 6) | (0x20 if lkas_active else 0)
    b[5] = lkas_torque_raw & 0xFF
    b[6] = ((lkas_status & 0x0F) << 4) | (counter & 0x0F)
    b[7] = nissan_checksum(bytes(b[:7]))
    return bytes(b)


class TestLkasFrame(unittest.TestCase):
    def test_layout_angle_zero(self):
        f = build_lkas(0.0, 0, lka_active=True, max_torque_nm=0.5)
        # raw = 1310*100 = 131000 = 0x1FFB8, top 18 bits of 24-bit field -> <<6 = 0x7FEE00
        self.assertEqual(f[0:3], bytes([0x7F, 0xEE, 0x00]))
        self.assertEqual(f[3], 0x80)
        self.assertEqual(f[4], 50)
        self.assertEqual(f[5], 0x80)
        self.assertEqual(f[6], 0x10)
        self.assertEqual(f[7], crc8_j1850_bitwise(f[:7]))
        self.assertEqual(nissan_checksum(f[:7]), f[7])

    def test_layout_angle_five_and_roundtrip(self):
        f = build_lkas(5.0, 3, lka_active=True, max_torque_nm=0.2)
        self.assertEqual(f[0:3], bytes([0x7F, 0x71, 0x00]))
        self.assertEqual(f[4], 20)
        self.assertEqual(f[6], 0x13)
        self.assertAlmostEqual(decode_lkas(f)["desired_angle_deg"], 5.0, places=2)
        f2 = build_lkas(-5.0, 15, lka_active=False, max_torque_nm=0.0)
        self.assertAlmostEqual(decode_lkas(f2)["desired_angle_deg"], -5.0, places=2)
        self.assertEqual(f2[6], 0x0F)
        self.assertEqual(f2[4], 0)

    def test_crc_matches_independent_implementation(self):
        for i in range(256):
            data = bytes([(i * 37 + j * 91) & 0xFF for j in range(7)])
            self.assertEqual(nissan_checksum(data), crc8_j1850_bitwise(data))

    def test_safety_limits(self):
        with self.assertRaises(ValueError):
            build_lkas(0.0, 0, True, 1.01)
        with self.assertRaises(ValueError):
            build_lkas(601.0, 0, True, 0.1)
        with self.assertRaises(ValueError):
            build_lkas(0.0, 0, True, -0.1)

    def test_status_decode(self):
        for angle, torque, active, tq, cnt, status in [
            (5.0, 1.0, True, 50, 7, 6),
            (-12.34, 0.0, False, 0, 0, 5),
            (0.0, -2.5, True, 200, 15, 9),
        ]:
            f = make_status_frame(angle, torque, active, tq, cnt, status)
            d = decode_steer_status(f)
            self.assertAlmostEqual(d["steer_angle_deg"], angle, places=2)
            self.assertAlmostEqual(d["driver_torque_nm"], torque, places=2)
            self.assertEqual(d["lkas_active"], active)
            self.assertEqual(d["lkas_torque_raw"], tq)
            self.assertEqual(d["counter"], cnt)
            self.assertEqual(d["lkas_status"], status)
            self.assertTrue(d["crc8_j1850_match"])

    def test_lkas_shape(self):
        self.assertTrue(looks_like_lkas(build_lkas(0.0, 0, False, 0.0)))
        self.assertTrue(looks_like_lkas(build_lkas(10.0, 5, True, 0.2)))
        self.assertFalse(looks_like_lkas(build_lkas(0.0, 0, False, 0.0)[:-1] + b"\x00"))
        self.assertFalse(looks_like_lkas(b"\x00" * 8))


class TestLogs(unittest.TestCase):
    def test_candump_roundtrip_and_parse(self):
        frames = [
            LogFrame(1700000000.000000, 0x285, bytes.fromhex("7FEE00801480105A")),
            LogFrame(1700000000.010000, 0x169, build_lkas(5.0, 1)),
            LogFrame(1700000000.020000, 0x18FF50E5, bytes.fromhex("0102030405060708"), extended=True),
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.log"
            write_candump(p, frames)
            got = read_log(p)
        self.assertEqual(len(got), 3)
        self.assertEqual(got[0].t, 0.0)
        self.assertAlmostEqual(got[1].t, 0.01, places=6)
        self.assertEqual(got[1].arb_id, 0x169)
        self.assertEqual(got[1].data, frames[1].data)
        self.assertTrue(got[2].extended)
        self.assertEqual(got[2].arb_id, 0x18FF50E5)

    def test_candump_bracket_format(self):
        text = (
            "(100.500000) can0 169 [8] 7F 71 00 80 14 80 10 5A\n"
            "(100.510000) can0 285#7FEE00801480105A\n"
        )
        from zbench.logs import parse_candump
        got = parse_candump(text.splitlines())
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0].arb_id, 0x169)
        self.assertEqual(got[0].data[1], 0x71)
        self.assertEqual(got[1].arb_id, 0x285)

    def test_asc(self):
        text = (
            "; comment\n"
            "0.000000 1  169  Rx   d 8 7F EE 00 80 14 80 10 5A\n"
            "0.010000 1  285  Rx   d 8 00 00 00 00 00 00 00 00\n"
        )
        from zbench.logs import parse_asc
        got = parse_asc(text.splitlines())
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0].arb_id, 0x169)
        self.assertEqual(bytes(got[0].data), bytes.fromhex("7FEE00801480105A"))

    def test_csv_savvycan_and_simple(self):
        savvy = (
            "Time Stamp,ID,Extended,Dir,Bus,LEN,D1,D2,D3,D4,D5,D6,D7,D8\n"
            "1.000000,169,0,Rx,0,8,7F,71,00,80,14,80,10,5A\n"
            "1.010000,285,0,Rx,0,8,7F,EE,00,80,14,80,10,5A\n"
        )
        simple = "timestamp,id,data\n2.0,169,7F 71 00 80 14 80 10 5A\n2.1,285,7FEE00801480105A\n"
        from zbench.logs import parse_csv
        g1 = parse_csv(savvy.splitlines())
        g2 = parse_csv(simple.splitlines())
        self.assertEqual(len(g1), 2)
        self.assertEqual(g1[0].arb_id, 0x169)
        self.assertEqual(g1[0].data, bytes.fromhex("7F7100801480105A"))
        self.assertEqual(len(g2), 2)
        self.assertEqual(g2[1].arb_id, 0x285)

    def test_summarize_and_analyze(self):
        frames = []
        for i in range(50):
            frames.append(LogFrame(i * 0.02, 0x285, (100 + i).to_bytes(2, "big") + b"\x00\x00\x00\x00\x00\x00"))
        for i in range(50):
            frames.append(LogFrame(i * 0.02, 0x169, build_lkas(0.0, i % 16, False, 0.0)))
        frames.append(LogFrame(0.5, 0x185, make_status_frame(5.0, 1.0, True, 50, 7, 6)))
        rows = {r["id"]: r for r in summarize(frames)}
        self.assertEqual(rows[0x285]["count"], 50)
        self.assertAlmostEqual(rows[0x285]["hz"], 50.0, places=1)
        self.assertEqual(rows[0x169]["lkas_shape_matches"], 50)
        known = analyze_known(frames)
        self.assertIn("0x169 LKAS", known)
        self.assertIn("0x185 STEER_TORQUE_SENSOR", known)
        self.assertAlmostEqual(known["0x185 STEER_TORQUE_SENSOR"]["steer_angle_deg"], 5.0, places=2)
        self.assertTrue(known["0x185 STEER_TORQUE_SENSOR"]["lkas_active"])


class TestProfile(unittest.TestCase):
    def test_profile_shape(self):
        p = make_profile(5.0, torque_nm=0.4, ramp_s=1.0, hold_s=2.0, release_s=1.0, delay_s=0.5)
        self.assertEqual(p.state(0.0), (0.0, 0.0, False))
        self.assertEqual(p.state(0.49), (0.0, 0.0, False))
        a, tq, active = p.state(1.0)  # halfway through ramp (0.5 + 0.5)
        self.assertAlmostEqual(a, 2.5, places=3)
        self.assertAlmostEqual(tq, 0.2, places=3)
        self.assertTrue(active)
        self.assertEqual(p.state(2.0), (5.0, 0.4, True))
        a, tq, active = p.state(4.0)  # halfway through release (0.5+1+2 = 3.5 -> 0.5 into 1.0)
        self.assertAlmostEqual(a, 2.5, places=3)
        self.assertAlmostEqual(tq, 0.2, places=3)
        self.assertTrue(active)
        self.assertEqual(p.state(4.5), (0.0, 0.0, False))

    def test_profile_validation(self):
        with self.assertRaises(ValueError):
            validate_profile(SteerProfile(angle_deg=5, torque_nm=1.5, ramp_s=1))
        with self.assertRaises(ValueError):
            validate_profile(SteerProfile(angle_deg=5, torque_nm=0.2, ramp_s=0.1))
        with self.assertRaises(ValueError):
            validate_profile(SteerProfile(angle_deg=700, torque_nm=0.2, ramp_s=100))
        self.assertEqual(make_profile(5.0).ramp_s, 1.0)
        self.assertEqual(make_profile(-20.0).ramp_s, 4.0)


class TestReplayVirtual(unittest.TestCase):
    def setUp(self):
        self.ch = f"zb-{os.getpid()}-{time.time_ns()}"
        self.tool_bus = can.Bus(interface="virtual", channel=self.ch)
        self.listen_bus = can.Bus(interface="virtual", channel=self.ch)

    def tearDown(self):
        self.tool_bus.shutdown()
        self.listen_bus.shutdown()

    def test_replay_with_injection(self):
        frames = []
        t = 0.0
        i = 0
        while t <= 0.981:
            frames.append(LogFrame(t, 0x285, (100 + i).to_bytes(2, "big") + b"\x00" * 6))
            t += 0.02
            i += 1
        for k in range(10):
            frames.append(LogFrame(k * 0.1, 0x30F, bytes([0x08, 0, 0])))
        # logged 0x169 frames that must be suppressed (invalid LKAS shape)
        for k in range(20):
            frames.append(LogFrame(k * 0.05, 0x169, b"\xAA" * 8))
        frames.sort(key=lambda f: f.t)

        profile = make_profile(5.0, torque_nm=0.3, ramp_s=0.3, hold_s=0.2,
                               release_s=0.2, delay_s=0.1)
        rx_path = Path(tempfile.mkdtemp()) / "rx.log"
        lines: list[str] = []
        result: dict = {}

        def worker():
            result["stats"] = run_replay(
                self.tool_bus, frames, duration=1.0, steer=profile, steer_hz=100.0,
                status_id=0x185, out=lines.append, rx_out_path=str(rx_path),
            )

        th = threading.Thread(target=worker, daemon=True)
        wall0 = time.perf_counter()
        th.start()
        received: list[tuple[float, int, bytes]] = []
        next_status = 0.0
        while th.is_alive() or time.perf_counter() - wall0 < 1.15:
            now = time.perf_counter()
            if th.is_alive() and now - wall0 >= next_status:
                sf = make_status_frame(2.5, 0.5, True, 30, int(next_status * 20) % 16, 6)
                self.listen_bus.send(can.Message(arbitration_id=0x185, data=sf, is_extended_id=False))
                next_status = now - wall0 + 0.05
            got_any = False
            while True:
                msg = self.listen_bus.recv(timeout=0)
                if msg is None:
                    break
                received.append((time.perf_counter(), msg.arbitration_id, bytes(msg.data)))
                got_any = True
            if not th.is_alive() and not got_any:
                break
            time.sleep(0.001)
        th.join(timeout=2.0)
        self.assertIn("stats", result)
        stats = result["stats"]

        steer = [(t, d) for t, cid, d in received if cid == 0x169]
        wheel = [x for x in received if x[1] == 0x285]
        cruise = [x for x in received if x[1] == 0x30F]
        self.assertEqual(len(wheel), 50)
        self.assertEqual(len(cruise), 10)
        self.assertEqual(stats.sent_log, 60)
        self.assertGreaterEqual(stats.dropped_log, 20)
        self.assertGreaterEqual(len(steer), 95)
        self.assertLessEqual(len(steer), 115)
        self.assertEqual(len(steer), stats.sent_steer)
        # all received steer frames must be valid LKAS shape (logged ones dropped)
        for _, d in steer:
            self.assertTrue(looks_like_lkas(d), d.hex())
        dec = [decode_lkas(d) for _, d in steer]
        self.assertTrue(all(x["checksum_ok"] for x in dec))
        self.assertAlmostEqual(max(x["desired_angle_deg"] for x in dec), 5.0, places=1)
        self.assertAlmostEqual(max(x["max_torque_nm"] for x in dec), 0.3, places=2)
        self.assertTrue(any(x["lka_active"] for x in dec))
        self.assertFalse(dec[-1]["lka_active"])
        # counters increment mod 16 across all sent frames
        counters = [x["counter"] for x in dec]
        for a, b in zip(counters, counters[1:]):
            self.assertEqual(b, (a + 1) & 0x0F)
        # timing: median interval ~10 ms
        ts = [t for t, _ in steer]
        gaps = sorted((b - a) * 1000.0 for a, b in zip(ts, ts[1:]))
        median = gaps[len(gaps) // 2]
        self.assertGreater(median, 7.0)
        self.assertLess(median, 14.0)
        self.assertGreater(stats.status_updates, 0)
        self.assertEqual(stats.last_status["lkas_status"], 6)
        self.assertAlmostEqual(stats.last_status["steer_angle_deg"], 2.5, places=2)
        self.assertGreater(stats.rx, 0)
        # rx log captured the mock status frames
        self.assertTrue(rx_path.exists())
        rx_frames = read_log(rx_path)
        self.assertTrue(any(f.arb_id == 0x185 for f in rx_frames))

    def test_loop_and_speed(self):
        frames = [LogFrame(i * 0.1, 0x100, bytes([i & 0xFF])) for i in range(5)]  # span 0.4s
        result: dict = {}

        def worker():
            result["stats"] = run_replay(self.tool_bus, frames, loop=True, speed=2.0,
                                         duration=1.0, out=lambda s: None)

        th = threading.Thread(target=worker, daemon=True)
        th.start()
        received = []
        end = time.perf_counter() + 1.4
        while time.perf_counter() < end:
            m = self.listen_bus.recv(timeout=0.02)
            if m is not None:
                received.append(m)
            elif not th.is_alive():
                break
        th.join(timeout=1.0)
        # 0.4s of log at 2x speed = 0.2s per loop -> ~5 loops * 5 frames = 25 frames in 1s
        n = sum(1 for m in received if m.arbitration_id == 0x100)
        self.assertGreaterEqual(n, 20)
        self.assertLessEqual(n, 30)
        self.assertEqual(result["stats"].sent_log, n)

    def test_inject_only(self):
        profile = make_profile(1.0, torque_nm=0.1, ramp_s=0.2, hold_s=0.1, release_s=0.2, delay_s=0.1)
        result = {}
        lines = []

        def worker():
            result["stats"] = run_replay(self.tool_bus, [], steer=profile, out=lines.append)

        th = threading.Thread(target=worker, daemon=True)
        th.start()
        got = []
        end = time.perf_counter() + 2.0
        while time.perf_counter() < end:
            m = self.listen_bus.recv(timeout=0.02)
            if m is not None:
                got.append(m)
            elif not th.is_alive():
                break
        th.join(timeout=1.0)
        steer = [m for m in got if m.arbitration_id == 0x169]
        self.assertGreater(len(steer), 40)
        dec = [decode_lkas(bytes(m.data)) for m in steer]
        self.assertAlmostEqual(max(x["desired_angle_deg"] for x in dec), 1.0, places=2)
        # final frame(s) neutral: inactive and zero torque
        self.assertFalse(dec[-1]["lka_active"])
        self.assertEqual(dec[-1]["max_torque_nm"], 0.0)


class TestUdsVirtual(unittest.TestCase):
    def test_probe_multiframe(self):
        ch = f"zb-uds-{os.getpid()}-{time.time_ns()}"
        tester = can.Bus(interface="virtual", channel=ch)
        ecu = can.Bus(interface="virtual", channel=ch)
        stop = threading.Event()
        part_payload = bytes([0x62, 0xF1, 0x87]) + b"49004-6GP4A"

        def ecu_loop():
            pending_cf = None
            while not stop.is_set():
                msg = ecu.recv(timeout=0.05)
                if msg is None:
                    continue
                if msg.arbitration_id != 0x742:
                    continue
                d = bytes(msg.data)
                if not d:
                    continue
                pci = d[0] >> 4
                if pci == 3:
                    # flow control from tester -> send consecutive frames
                    if pending_cf is not None:
                        payload = pending_cf
                        pending_cf = None
                        chunk = payload[6:]
                        seq = 1
                        while chunk:
                            part, chunk = chunk[:7], chunk[7:]
                            fr = bytes([0x20 | (seq & 0x0F)]) + part + bytes(7 - len(part))
                            ecu.send(can.Message(arbitration_id=0x762, data=fr, is_extended_id=False))
                            seq += 1
                    continue
                if pci != 0:
                    continue
                n = d[0] & 0x0F
                req = d[1:1 + n]
                if req == bytes([0x3E, 0x00]):
                    resp = bytes([0x7E, 0x00])
                elif req == bytes([0x10, 0x01]):
                    resp = bytes([0x50, 0x01])
                elif req == bytes([0x10, 0x03]):
                    resp = bytes([0x50, 0x03])
                elif req[:3] == bytes([0x22, 0xF1, 0x87]):
                    ln = len(part_payload)
                    ff = bytes([0x10 | ((ln >> 8) & 0x0F), ln & 0xFF]) + part_payload[:6]
                    ecu.send(can.Message(arbitration_id=0x762, data=ff, is_extended_id=False))
                    pending_cf = part_payload
                    continue
                elif req == bytes([0x19, 0x02]):
                    resp = bytes([0x59, 0x02, 0xFF])
                elif req[:1] == bytes([0x22]):
                    resp = bytes([0x7F, 0x22, 0x31])
                else:
                    resp = bytes([0x7F, req[0] if req else 0, 0x11])
                data = bytes([len(resp)]) + resp + bytes(7 - len(resp))
                ecu.send(can.Message(arbitration_id=0x762, data=data, is_extended_id=False))

        th = threading.Thread(target=ecu_loop, daemon=True)
        th.start()
        try:
            lines: list[str] = []
            res = probe(tester, dids=(0xF187,), read_dtc=True, out=lines.append)
            self.assertEqual(res["tester_present"], b"\x7e\x00")
            self.assertEqual(res["session_default"], b"\x50\x01")
            self.assertEqual(res["session_extended"], b"\x50\x03")
            self.assertEqual(res["dids"][0xF187], part_payload)
            self.assertEqual(res["dtc"], b"\x59\x02\xff")
            self.assertTrue(any("49004-6GP4A" in ln for ln in lines))
            # single-frame request/response helper
            r = isotp_request(tester, 0x742, 0x762, bytes([0x3E, 0x00]), 0.5)
            self.assertEqual(r, b"\x7e\x00")
        finally:
            stop.set()
            th.join(timeout=1.0)
            tester.shutdown()
            ecu.shutdown()


class TestSynthetic(unittest.TestCase):
    def test_synthetic_frames(self):
        from zbench.synthetic import synthetic_frames
        p = make_profile(5.0, torque_nm=0.2, ramp_s=1.0, hold_s=1.0,
                         release_s=1.0, delay_s=0.5)
        frames = synthetic_frames(1.2, speed_kph=60.0, profile=p)
        rows = {r["id"]: r for r in summarize(frames)}
        for cid in (0x002, 0x285, 0x284, 0x29A, 0x2B1, 0x30F, 0x239, 0x15C,
                    0x20B, 0x1B6, 0x41F, 0x454, 0x02A, 0x421, 0x60D, 0x4F9):
            self.assertIn(cid, rows, f"missing 0x{cid:03X}")
        self.assertNotIn(0x185, rows)
        self.assertNotIn(0x169, rows)
        self.assertGreater(rows[0x285]["count"], 100)
        b = next(f.data for f in reversed(frames) if f.arb_id == 0x285)
        self.assertAlmostEqual(int.from_bytes(b[0:2], "big") * 0.005, 60.0, places=2)
        for f in [f for f in frames if f.arb_id == 0x002][::10]:
            raw = int.from_bytes(f.data[0:2], "little", signed=True)
            self.assertAlmostEqual(raw * -0.1, p.state(f.t)[0], delta=0.15)
            self.assertEqual(f.data[3], 0x07)
        # all timestamps within [0, duration)
        self.assertGreaterEqual(min(f.t for f in frames), 0.0)
        self.assertLess(max(f.t for f in frames), 1.2)

    def test_baseline_cli_dry_run(self):
        r = subprocess.run(
            [sys.executable, str(BENCH / "zbench.py"), "baseline", "--duration", "1",
             "--angle", "3", "--dry-run"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("synthetic Nissan-family baseline", r.stdout)
        self.assertIn("dry run", r.stdout)

    def test_rehearse_cli_dry_run(self):
        r = subprocess.run(
            [sys.executable, str(BENCH / "zbench.py"), "rehearse", "--dry-run"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("rehearse ->", r.stdout)
        self.assertIn("dry run", r.stdout)


class TestCli(unittest.TestCase):
    def test_cli_dry_run_and_analyze(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "fixture.log"
            frames = []
            for i in range(100):
                frames.append(LogFrame(i * 0.01, 0x169, build_lkas(0.0, i % 16, False, 0.0)))
            for i in range(50):
                frames.append(LogFrame(i * 0.02, 0x285, b"\x00" * 8))
            frames.sort(key=lambda f: f.t)
            write_candump(log, frames)
            r = subprocess.run(
                [sys.executable, str(BENCH / "zbench.py"), "replay", str(log),
                 "--angle", "5", "--torque", "0.2", "--dry-run"],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Steer profile", r.stdout)
            self.assertIn("dry run", r.stdout)
            r2 = subprocess.run(
                [sys.executable, str(BENCH / "zbench.py"), "analyze", str(log), "--json"],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertIn("lkas_shape_matches", r2.stdout)

    def test_cli_rejects_unsafe_profile(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "f.log"
            write_candump(log, [LogFrame(0.0, 0x100, b"\x00")])
            r = subprocess.run(
                [sys.executable, str(BENCH / "zbench.py"), "inject", "--angle", "5",
                 "--torque", "2.0", "--dry-run"],
                capture_output=True, text=True, timeout=30,
            )
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("safety", (r.stdout + r.stderr).lower())

    def test_analyze_candidate(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "cand.log"
            frames = [LogFrame(i * 0.01, 0x333, build_lkas(0.0, i % 16, False, 0.0)) for i in range(50)]
            write_candump(log, frames)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(["analyze", str(log)])
            self.assertEqual(rc, 0)
            self.assertIn("candidate 0x333", buf.getvalue())


class TestPandaProtocol(unittest.TestCase):
    def test_legacy_roundtrip_and_layout(self):
        f = build_lkas(5.0, 3, True, 0.2)
        p = pack_packet_legacy(0x169, f, bus=0)
        self.assertEqual(len(p), 16)
        # RIR = (0x169 << 21) | 1, DLC/bus header = len | (bus << 4)
        self.assertEqual(p[:4], bytes.fromhex("0100202d"))
        self.assertEqual(p[4:8], bytes.fromhex("08000000"))
        got = parse_packets_legacy(p)
        self.assertEqual(len(got), 1)
        addr, data, ext, bus = got[0]
        self.assertEqual(addr, 0x169)
        self.assertEqual(data, f)
        self.assertFalse(ext)
        self.assertEqual(bus, 0)

    def test_legacy_extended_and_multiple(self):
        d1 = b"\xDE\xAD\xBE\xEF"
        d2 = b"\x01\x02\x03"
        raw = pack_packet_legacy(0x18FF50E5, d1, 2) + pack_packet_legacy(0x7FF, d2, 0)
        got = parse_packets_legacy(raw)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0][0], 0x18FF50E5)
        self.assertTrue(got[0][2])
        self.assertEqual(got[0][1], d1)
        self.assertEqual(got[0][3], 2)
        self.assertEqual(got[1][0], 0x7FF)
        self.assertEqual(got[1][1], d2)
        self.assertFalse(got[1][2])

    def test_v4_roundtrip_and_known_vector(self):
        f = build_lkas(5.0, 3, True, 0.2)
        p = pack_packet_v4(0x169, f, bus=0)
        self.assertEqual(p.hex(), "80480b0000b67f7100801480137c")
        frames, leftover = parse_packets_v4(p + p[:3])
        self.assertEqual(len(frames), 1)
        self.assertEqual(leftover, p[:3])
        self.assertEqual(frames[0][0], 0x169)
        self.assertEqual(frames[0][1], f)
        self.assertFalse(frames[0][2])
        self.assertEqual(frames[0][3], 0)

    def test_v4_multiple_extended_and_bus(self):
        raw = (pack_packet_v4(0x169, build_lkas(0.0, 0, False, 0.0), 0) +
               pack_packet_v4(0x18FF50E5, b"\x01\x02", 2))
        frames, leftover = parse_packets_v4(raw)
        self.assertEqual(leftover, b"")
        self.assertEqual(len(frames), 2)
        self.assertEqual(frames[1][0], 0x18FF50E5)
        self.assertTrue(frames[1][2])
        self.assertEqual(frames[1][3], 2)
        self.assertEqual(frames[1][1], b"\x01\x02")

    def test_v4_bad_checksum_raises(self):
        p = bytearray(pack_packet_v4(0x169, b"\x00" * 8, 0))
        p[-1] ^= 0xFF
        with self.assertRaises(ValueError):
            parse_packets_v4(bytes(p))

    def test_interface_aliases(self):
        self.assertEqual(normalize_interface("grey_panda"), "panda")
        self.assertEqual(normalize_interface("panda"), "panda")
        self.assertEqual(default_channel("panda"), 0)


class TestSteerController(unittest.TestCase):
    def test_validation(self):
        with self.assertRaises(ValueError):
            SteerController(torque_nm=1.5)
        with self.assertRaises(ValueError):
            SteerController(rate_deg_s=21)
        with self.assertRaises(ValueError):
            SteerController(max_angle_deg=0)
        with self.assertRaises(ValueError):
            SteerController(deadzone=1.0)

    def test_deadman_release_is_immediate_neutral(self):
        c = SteerController(max_angle_deg=30, rate_deg_s=20)
        a, t, active = c.update(1.0, True, 0.5)
        self.assertGreater(a, 0)
        self.assertTrue(active)
        a, t, active = c.update(1.0, False, 0.01)
        self.assertEqual((a, t, active), (0.0, 0.0, False))
        self.assertEqual(c.angle_deg, 0.0)

    def test_deadzone_and_invert(self):
        c = SteerController(max_angle_deg=40, deadzone=0.1)
        self.assertEqual(c.target_from_stick(0.05), 0.0)
        self.assertAlmostEqual(c.target_from_stick(1.0), 40.0)
        self.assertAlmostEqual(c.target_from_stick(-1.0), -40.0)
        self.assertAlmostEqual(c.target_from_stick(0.55), 20.0)
        ci = SteerController(max_angle_deg=40, deadzone=0.1, invert=True)
        self.assertAlmostEqual(ci.target_from_stick(1.0), -40.0)

    def test_slew_rate_limit(self):
        c = SteerController(max_angle_deg=30, rate_deg_s=10)
        a, t, active = c.update(1.0, True, 0.1)
        self.assertAlmostEqual(a, 1.0)
        self.assertAlmostEqual(t, 0.3)
        self.assertTrue(active)
        a, t, active = c.update(1.0, True, 0.1)
        self.assertAlmostEqual(a, 2.0)
        a, t, active = c.update(0.0, True, 0.1)
        self.assertAlmostEqual(a, 1.0)
        self.assertTrue(active)

    def test_center_stick_goes_inactive(self):
        c = SteerController(max_angle_deg=30, rate_deg_s=20)
        c.update(1.0, True, 0.1)
        a, t, active = c.update(0.0, True, 5.0)
        self.assertEqual((a, t, active), (0.0, 0.0, False))


class _FakeGamepad:
    name = "fake-pad"

    def __init__(self, stick=0.0, armed=False, quit_after=None):
        self.stick = stick
        self.armed = armed
        self.quit_after = quit_after
        self.t0 = time.perf_counter()
        self.polls = 0

    def poll(self):
        self.polls += 1
        if self.quit_after is not None and time.perf_counter() - self.t0 >= self.quit_after:
            return 0.0, False, True
        return self.stick, self.armed, False


class TestDriveVirtual(unittest.TestCase):
    def _run(self, pad, duration=0.35, **kwargs):
        chan = f"zb_drive_{time.time_ns()}"
        drive_bus = can.Bus(interface="virtual", channel=chan)
        cap_bus = can.Bus(interface="virtual", channel=chan)
        ctrl = kwargs.pop("controller", SteerController(max_angle_deg=30, torque_nm=0.3,
                                                         rate_deg_s=20, deadzone=0.05))
        try:
            stats = run_drive(drive_bus, pad, ctrl, duration=duration,
                              telemetry_interval=0, out=lambda _s: None, **kwargs)
        finally:
            drive_bus.shutdown()
        msgs = []
        while True:
            m = cap_bus.recv(timeout=0)
            if m is None:
                break
            msgs.append(m)
        cap_bus.shutdown()
        return stats, msgs

    def test_held_stick_sends_active_frames_and_neutral_exit(self):
        pad = _FakeGamepad(stick=1.0, armed=True)
        stats, msgs = self._run(pad, duration=0.35)
        self.assertGreater(stats.sent_steer, 25)
        self.assertGreater(stats.sent_steer_active, 15)
        self.assertEqual({m.arbitration_id for m in msgs}, {LKAS_ID})
        dec = [decode_lkas(bytes(m.data)) for m in msgs]
        self.assertGreater(max(abs(d["desired_angle_deg"]) for d in dec), 2.0)
        self.assertTrue(all(d["checksum_ok"] for d in dec))
        # final neutral frames sent in finally
        last3 = dec[-3:]
        for d in last3:
            self.assertEqual(d["desired_angle_deg"], 0.0)
            self.assertEqual(d["max_torque_nm"], 0.0)
            self.assertFalse(d["lka_active"])

    def test_deadman_released_is_always_neutral(self):
        pad = _FakeGamepad(stick=1.0, armed=False)
        stats, msgs = self._run(pad, duration=0.15)
        self.assertGreater(stats.sent_steer, 10)
        self.assertEqual(stats.sent_steer_active, 0)
        for m in msgs:
            d = decode_lkas(bytes(m.data))
            self.assertEqual(d["desired_angle_deg"], 0.0)
            self.assertEqual(d["max_torque_nm"], 0.0)
            self.assertFalse(d["lka_active"])

    def test_replay_baseline_with_drive(self):
        frames = read_log(BENCH / "sample_synthetic.log")
        pad = _FakeGamepad(stick=0.5, armed=True)
        stats, msgs = self._run(pad, duration=0.3, log_frames=frames, loop=True, replay_speed=1.0)
        self.assertGreater(stats.sent_log, 10)
        self.assertGreater(stats.dropped_log, 0)
        self.assertGreater(stats.sent_steer, 20)
        self.assertNotIn(0x169, [m.arbitration_id for m in msgs if m.arbitration_id != LKAS_ID])

    def test_drive_cli_dry_run(self):
        r = subprocess.run(
            [sys.executable, str(BENCH / "zbench.py"), "drive", "--interface", "virtual",
             "--channel", "x", "--replay", str(BENCH / "sample_synthetic.log"),
             "--loop", "--dry-run"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("drive:", r.stdout)
        self.assertIn("dry run", r.stdout)
        self.assertIn("replay baseline", r.stdout)


class _FakePandaUsb:
    def __init__(self, can_version=4, allow_tx=True):
        self.can_version = can_version
        self.allow_tx = allow_tx
        self.health_version = 16 if can_version == 4 else 0
        self.safety_mode = 0
        self.ctrl_writes = []
        self.writes = []
        self.loopback = False
        self.channel_speed = None

    def set_configuration(self):
        pass

    def is_kernel_driver_active(self, _iface):
        return False

    def ctrl_transfer(self, req_type, req, value, index, data_or_len, timeout=None):
        if req_type & 0x80:  # IN
            if req == 0xC1:
                return b"\x02"
            if req == 0xD6:
                return b"grey-test\x00"
            if req == 0xDD:
                if self.can_version == 0:
                    raise RuntimeError("unsupported")
                return bytes([self.health_version, self.can_version, 5])
            if req == 0xD2:
                if self.health_version == 16:
                    buf = bytearray(HEALTH_STRUCT_NEW.size)
                    buf[36] = self.safety_mode
                    return bytes(buf)
                buf = bytearray(HEALTH_STRUCT_OLD.size)
                buf[38] = self.safety_mode
                return bytes(buf)
            return b""
        # OUT
        self.ctrl_writes.append((req, value, index))
        if req == 0xDC:
            self.safety_mode = value if self.allow_tx else 0
        elif req == 0xDE:
            self.channel_speed = index
        elif req == 0xE5:
            self.loopback = bool(value)
        return None

    def write(self, endpoint, data, timeout=None):
        self.writes.append((endpoint, bytes(data)))
        return len(data)


class TestPandaDeviceFake(unittest.TestCase):
    def _make(self, fake):
        from unittest import mock
        from zbench import panda as pm
        with mock.patch.object(pm, "_find_panda", return_value=(fake, "FakeSerial")), \
             mock.patch("usb.util.claim_interface"), \
             mock.patch("usb.util.release_interface"), \
             mock.patch("usb.util.dispose_resources"):
            return pm.PandaDevice(serial=None, channel=0, bitrate=500000, start_reader=False)

    def test_v4_open_tx_and_channel_filter(self):
        fake = _FakePandaUsb(can_version=4, allow_tx=True)
        dev = self._make(fake)
        try:
            info = dev.info()
            self.assertEqual(info["type"], "grey panda")
            self.assertEqual(info["protocol"], "v4")
            self.assertEqual(info["version"], "grey-test")
            self.assertEqual(fake.channel_speed, 5000)
            f = build_lkas(3.0, 1, True, 0.2)
            dev.send(0x169, f)
            self.assertTrue(fake.writes)
            self.assertEqual(fake.writes[-1][0], 0x03)
            frames, leftover = parse_packets_v4(fake.writes[-1][1])
            self.assertEqual(leftover, b"")
            self.assertEqual(frames[0][0], 0x169)
            self.assertEqual(frames[0][1], f)
            # receive: mismatched channel ignored, echo skipped, channel 0 returned
            dev._rxq.put((0x185, b"\x01" * 8, 1))
            dev._rxq.put((0x185, b"\x02" * 8, 0x80))
            dev._rxq.put((0x185, b"\x03" * 8, 0))
            msg = dev.recv(timeout=0.1)
            self.assertIsNotNone(msg)
            self.assertEqual(msg.arbitration_id, 0x185)
            self.assertEqual(bytes(msg.data), b"\x03" * 8)
        finally:
            dev.close()
        # close resets safety to silent
        self.assertEqual(fake.safety_mode, 0)

    def test_legacy_open_sends_16_byte_packets(self):
        fake = _FakePandaUsb(can_version=0, allow_tx=True)
        dev = self._make(fake)
        try:
            self.assertEqual(dev.protocol, "legacy")
            f = build_lkas(-4.0, 7, True, 0.3)
            dev.send(0x169, f)
            self.assertEqual(fake.writes[-1][1], pack_packet_legacy(0x169, f, 0))
            self.assertEqual(len(fake.writes[-1][1]), 16)
            got = parse_packets_legacy(fake.writes[-1][1])
            self.assertEqual(got[0][1], f)
        finally:
            dev.close()

    def test_release_firmware_refuses_tx_with_clear_error(self):
        from zbench.panda import PandaError
        fake = _FakePandaUsb(can_version=4, allow_tx=False)
        dev = self._make(fake)
        try:
            with self.assertRaises(PandaError) as cm:
                dev.send(0x169, build_lkas(0.0, 0, False, 0.0))
            self.assertIn("release firmware", str(cm.exception))
            self.assertEqual(fake.writes, [])
        finally:
            dev.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
