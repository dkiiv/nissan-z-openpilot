"""Raw CAN backend for comma.ai panda hardware (including the legacy grey panda).

This does NOT use openpilot, the panda Python package, or the panda safety stack.
It talks to the USB device directly through pyusb/libusb and only depends on the
panda's tiny USB control + CAN bulk protocol.

Two on-wire CAN packet formats are supported:
  * legacy  fixed 16-byte packets, used by openpilot <= 0.7.10 firmware
  * v4      variable-length packets with XOR header/data checksum, used by the
            last panda firmware that still built for STM32F4 (grey/white/black)
The format is detected from the firmware's packet-version control request (0xdd).

TX requires SAFETY_ALLOUTPUT (17), which is only compiled into non-release
firmware. If the device is running release firmware it will refuse the mode and
this module raises a clear error instead of silently sending nothing.
"""
from __future__ import annotations

import queue
import struct
import sys
import threading
import time
from pathlib import Path

import can

REQUEST_IN = 0xC0   # USB_DIR_IN | USB_TYPE_VENDOR | USB_RECIP_DEVICE
REQUEST_OUT = 0x40  # USB_DIR_OUT | USB_TYPE_VENDOR | USB_RECIP_DEVICE

USB_VIDS = (0xBBAA, 0x3801)
USB_PIDS = (0xDDCC, 0xDDEE)

HW_TYPE_UNKNOWN = 0x00
HW_TYPE_WHITE = 0x01
HW_TYPE_GREY = 0x02
HW_TYPE_BLACK = 0x03
HW_TYPE_PEDAL = 0x04
HW_TYPE_UNO = 0x05
HW_TYPE_DOS = 0x06
HW_TYPE_RED = 0x07
HW_TYPE_RED_V2 = 0x08
HW_TYPE_TRES = 0x09
HW_TYPE_CUATRO = 0x0A

HW_TYPE_NAMES = {
    HW_TYPE_UNKNOWN: "unknown",
    HW_TYPE_WHITE: "white panda",
    HW_TYPE_GREY: "grey panda",
    HW_TYPE_BLACK: "black panda",
    HW_TYPE_PEDAL: "pedal",
    HW_TYPE_UNO: "uno",
    HW_TYPE_DOS: "dos",
    HW_TYPE_RED: "red panda",
    HW_TYPE_RED_V2: "red panda v2",
    HW_TYPE_TRES: "comma three panda",
    HW_TYPE_CUATRO: "comma four panda",
}

SAFETY_SILENT = 0
SAFETY_ALLOUTPUT = 17

# Control requests used by our subset of the protocol.
REQ_TYPE = 0xC1          # read hw type
REQ_HEALTH = 0xD2        # read health packet
REQ_VERSION = 0xD6       # read firmware version string
REQ_PACKET_VERSIONS = 0xDD  # read (health, can, can_health) packet versions
REQ_SAFETY = 0xDC        # write safety mode (wValue=mode, wIndex=param)
REQ_CAN_SPEED = 0xDE     # write CAN bitrate (wValue=bus, wIndex=kbps*10)
REQ_LOOPBACK = 0xE5      # write CAN loopback enable (wValue=0/1)
REQ_HEARTBEAT = 0xF3     # old firmware: reset EON heartbeat counter
REQ_HEARTBEAT_DISABLED = 0xF8  # new firmware: disable heartbeat checks

# struct formats copied from the panda Python library.
HEALTH_STRUCT_NEW = struct.Struct("<IIIIIIIIBBBBBHBBBHfBBHBHHB")
HEALTH_STRUCT_OLD = struct.Struct("<IIIIIIIIBBBBBBBBB")

DLC_TO_LEN = [0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64]
LEN_TO_DLC = {length: dlc for (dlc, length) in enumerate(DLC_TO_LEN)}
CANPACKET_HEAD_SIZE = 6


class PandaError(RuntimeError):
    pass


# ------------------------------------------------------------------ wire formats

def _xor_checksum(data: bytes) -> int:
    r = 0
    for b in data:
        r ^= b
    return r


def pack_packet_legacy(addr: int, dat: bytes, bus: int = 0) -> bytes:
    """Pack one classic CAN frame into the old fixed 16-byte panda packet."""
    dat = bytes(dat)
    if len(dat) > 8:
        raise ValueError("classic CAN payload max 8 bytes")
    transmit = 1
    extended = 4
    if addr >= 0x800:
        rir = (int(addr) << 3) | transmit | extended
    else:
        rir = (int(addr) << 21) | transmit
    snd = struct.pack("<II", rir, len(dat) | ((int(bus) & 0xFF) << 4)) + dat
    return snd.ljust(0x10, b"\x00")


def parse_packets_legacy(data: bytes) -> list[tuple[int, bytes, bool, int]]:
    """Parse old fixed 16-byte packets -> [(addr, payload, extended, bus_raw)]."""
    out: list[tuple[int, bytes, bool, int]] = []
    n = len(data) // 0x10
    for j in range(n * 0x10):
        if j % 0x10:
            continue
        chunk = data[j:j + 0x10]
        f1, f2 = struct.unpack("<II", chunk[:8])
        extended = bool(f1 & 4)
        if extended:
            addr = f1 >> 3
        else:
            addr = f1 >> 21
        dlc = min(f2 & 0x0F, 8)
        payload = bytes(chunk[8:8 + dlc])
        bus_raw = (f2 >> 4) & 0xFF
        out.append((addr, payload, extended, bus_raw))
    return out


def pack_packet_v4(addr: int, dat: bytes, bus: int = 0) -> bytes:
    """Pack one classic CAN frame into the v4 variable-length panda packet."""
    dat = bytes(dat)
    if len(dat) not in LEN_TO_DLC:
        raise ValueError(f"unsupported CAN payload length {len(dat)}")
    extended = 1 if addr >= 0x800 else 0
    header = bytearray(CANPACKET_HEAD_SIZE)
    word = (int(addr) << 3) | (extended << 2)
    header[0] = (LEN_TO_DLC[len(dat)] << 4) | ((int(bus) & 0x7) << 1)
    header[1] = word & 0xFF
    header[2] = (word >> 8) & 0xFF
    header[3] = (word >> 16) & 0xFF
    header[4] = (word >> 24) & 0xFF
    header[5] = _xor_checksum(bytes(header[:5]) + dat)
    return bytes(header) + dat


def parse_packets_v4(data: bytes) -> tuple[list[tuple[int, bytes, bool, int]], bytes]:
    """Parse v4 packets -> (frames, leftover_bytes)."""
    frames: list[tuple[int, bytes, bool, int]] = []
    dat = bytes(data)
    while len(dat) >= CANPACKET_HEAD_SIZE:
        header = dat[:CANPACKET_HEAD_SIZE]
        dlc_code = (header[0] >> 4) & 0x0F
        if dlc_code >= len(DLC_TO_LEN):
            raise ValueError(f"bad v4 DLC code {dlc_code}")
        data_len = DLC_TO_LEN[dlc_code]
        bus = (header[0] >> 1) & 0x7
        word = header[4] << 24 | header[3] << 16 | header[2] << 8 | header[1]
        extended = bool(word & 0x4)  # bit2 of word = extended flag
        addr = word >> 3
        if (header[1] >> 1) & 0x1:  # returned/echo flag
            bus += 128
        if header[1] & 0x1:         # rejected flag
            bus += 192
        if data_len > len(dat) - CANPACKET_HEAD_SIZE:
            break
        chunk = dat[:CANPACKET_HEAD_SIZE + data_len]
        if _xor_checksum(chunk) != 0:
            raise ValueError("v4 CAN packet checksum incorrect")
        payload = bytes(dat[CANPACKET_HEAD_SIZE:CANPACKET_HEAD_SIZE + data_len])
        frames.append((addr, payload, extended, bus))
        dat = dat[CANPACKET_HEAD_SIZE + data_len:]
    return frames, dat


# ------------------------------------------------------------------ USB plumbing

def _usb_kwargs() -> dict:
    if sys.platform.startswith("win"):
        try:
            from .bus import prepare_platform
            prepare_platform()
        except Exception:
            pass
    try:
        import libusb_package
        return {"backend": libusb_package.get_libusb1_backend()}
    except Exception:
        return {}


def list_panda_devices() -> list[dict]:
    """Scan USB for comma.ai pandas (including the grey panda)."""
    out: list[dict] = []
    try:
        import usb.core
        import usb.util
        kwargs = _usb_kwargs()
        for vid in USB_VIDS:
            for pid in USB_PIDS:
                try:
                    devs = usb.core.find(find_all=True, idVendor=vid, idProduct=pid, **kwargs)
                except Exception:
                    devs = []
                for d in devs or []:
                    def _get(attr):
                        try:
                            return getattr(d, attr)
                        except Exception:
                            return None
                    try:
                        serial = usb.util.get_string(d, d.iSerialNumber) if d.iSerialNumber else None
                    except Exception:
                        serial = _get("serial_number")
                    try:
                        product = usb.util.get_string(d, d.iProduct) if d.iProduct else None
                    except Exception:
                        product = _get("product")
                    out.append({
                        "vid": f"0x{vid:04x}",
                        "pid": f"0x{pid:04x}",
                        "bus": _get("bus"),
                        "address": _get("address"),
                        "product": product,
                        "serial": serial,
                    })
    except Exception:
        pass
    return out


def _find_panda(serial: str | None = None):
    import usb.core
    import usb.util
    kwargs = _usb_kwargs()
    for vid in USB_VIDS:
        for pid in USB_PIDS:
            try:
                devs = usb.core.find(find_all=True, idVendor=vid, idProduct=pid, **kwargs)
            except Exception:
                devs = []
            for d in devs or []:
                s = None
                try:
                    s = usb.util.get_string(d, d.iSerialNumber) if d.iSerialNumber else d.serial_number
                except Exception:
                    try:
                        s = d.serial_number
                    except Exception:
                        s = None
                if serial is None or s == serial:
                    return d, s
    raise PandaError(
        "no comma.ai panda found (USB VID:PID 0xbbaa/0x3801 : 0xddcc/0xddee). "
        "On Windows install the WinUSB driver for the panda with Zadig."
    )


class PandaDevice:
    """Minimal direct-USB driver for legacy/older panda firmware."""

    def __init__(self, serial: str | None = None, channel: int | None = 0,
                 bitrate: int = 500000, start_reader: bool = True):
        self.serial = serial
        self.channel = None if channel in (None, "", "all") else int(channel)
        self.bitrate = int(bitrate)
        self._ctrl_lock = threading.Lock()
        self._stop = threading.Event()
        self._rxq: queue.Queue = queue.Queue()
        self._overflow = b""
        self._tx_ready = False
        self._loopback = False
        self._reader_thread: threading.Thread | None = None
        self._heartbeat_thread: threading.Thread | None = None
        self._closed = True
        self._dev = None

        dev, found_serial = _find_panda(serial)
        self._dev = dev
        self.serial = found_serial or serial
        self._open_interface()
        self.type_byte = self.get_type()
        self.version = self.get_version()
        self.health_version, self.can_version, self.can_health_version = self.get_packet_versions()
        if self.can_version == 4:
            self.protocol = "v4"
        elif self.can_version == 0:
            self.protocol = "legacy"
        else:
            raise PandaError(
                f"unsupported panda CAN packet version {self.can_version} "
                "(supported: legacy fixed 16-byte, v4). Firmware may be too new or damaged."
            )
        self._closed = False

        # Make sure the selected CAN controller is at the requested speed.
        for b in ([self.channel] if self.channel is not None else [0, 1, 2]):
            try:
                self.set_can_speed_kbps(b, self.bitrate / 1000.0)
            except Exception:
                pass

        if self.protocol == "v4":
            try:
                # panda's own library does this outside openpilot so it does not
                # go silent when no heartbeat is sent.
                self._ctrl_write(REQ_HEARTBEAT_DISABLED, 0, 0)
            except Exception:
                self._start_heartbeat()
        else:
            self._start_heartbeat()

        if start_reader:
            self._reader_thread = threading.Thread(target=self._reader_loop,
                                                   name="panda-rx", daemon=True)
            self._reader_thread.start()

    # -------------------------------------------------------------- USB basics

    def _open_interface(self):
        import usb.util
        try:
            self._dev.set_configuration()
        except Exception:
            pass
        try:
            if not sys.platform.startswith("win"):
                try:
                    if self._dev.is_kernel_driver_active(0):
                        self._dev.detach_kernel_driver(0)
                except Exception:
                    pass
            usb.util.claim_interface(self._dev, 0)
        except Exception as e:
            raise PandaError(
                f"could not claim panda USB interface: {e}. "
                "On Windows install the WinUSB driver for the panda using Zadig."
            ) from e

    def _ctrl_read(self, req: int, value: int = 0, index: int = 0,
                   length: int = 0x40, timeout: int = 1000) -> bytes:
        with self._ctrl_lock:
            try:
                return bytes(self._dev.ctrl_transfer(REQUEST_IN, req, value, index,
                                                     length, timeout=timeout))
            except Exception as e:
                raise PandaError(f"panda control read 0x{req:02x} failed: {e}") from e

    def _ctrl_write(self, req: int, value: int = 0, index: int = 0,
                    timeout: int = 1000) -> None:
        with self._ctrl_lock:
            try:
                self._dev.ctrl_transfer(REQUEST_OUT, req, value, index, b"", timeout=timeout)
            except Exception as e:
                raise PandaError(f"panda control write 0x{req:02x} failed: {e}") from e

    # -------------------------------------------------------------- identity

    def get_type(self) -> int:
        try:
            b = self._ctrl_read(REQ_TYPE, length=0x40)
            return b[0] if b else HW_TYPE_UNKNOWN
        except Exception:
            return HW_TYPE_UNKNOWN

    def get_version(self) -> str:
        try:
            return self._ctrl_read(REQ_VERSION, length=0x40).decode("utf8", "replace").strip("\x00")
        except Exception:
            return ""

    def get_packet_versions(self) -> tuple[int, int, int]:
        try:
            b = self._ctrl_read(REQ_PACKET_VERSIONS, length=3)
            if len(b) == 3:
                return struct.unpack("<BBB", b)
        except Exception:
            pass
        return (0, 0, 0)

    def health(self) -> dict:
        try:
            if self.health_version == 16:
                dat = self._ctrl_read(REQ_HEALTH, length=HEALTH_STRUCT_NEW.size)
                a = HEALTH_STRUCT_NEW.unpack(dat[:HEALTH_STRUCT_NEW.size])
                return {
                    "safety_mode": a[12],
                    "safety_param": a[13],
                    "safety_tx_blocked": a[3],
                    "safety_rx_invalid": a[4],
                    "controls_allowed": bool(a[10]),
                    "faults": a[7],
                    "fault_status": a[14],
                    "voltage": a[1],
                    "uptime": a[0],
                }
            dat = self._ctrl_read(REQ_HEALTH, length=HEALTH_STRUCT_OLD.size)
            a = HEALTH_STRUCT_OLD.unpack(dat[:HEALTH_STRUCT_OLD.size])
            return {
                "safety_mode": a[14],
                "faults": a[7],
                "fault_status": a[15],
                "voltage": a[1],
                "uptime": a[0],
                "ignition_line": bool(a[8]),
                "ignition_can": bool(a[9]),
                "controls_allowed": bool(a[10]),
            }
        except Exception as e:
            return {"error": str(e)}

    def info(self) -> dict:
        return {
            "serial": self.serial,
            "type": HW_TYPE_NAMES.get(self.type_byte, f"0x{self.type_byte:02x}"),
            "type_hex": f"0x{self.type_byte:02x}",
            "version": self.version,
            "protocol": self.protocol,
            "can_packet_version": self.can_version,
            "health_packet_version": self.health_version,
            "channel": self.channel,
            "bitrate": self.bitrate,
            "health": self.health(),
        }

    # -------------------------------------------------------------- config

    def set_safety_mode(self, mode: int = SAFETY_ALLOUTPUT, param: int = 0) -> None:
        self._ctrl_write(REQ_SAFETY, mode, param)

    def set_can_speed_kbps(self, bus: int, kbps: float) -> None:
        self._ctrl_write(REQ_CAN_SPEED, int(bus), int(round(kbps * 10)))

    def set_loopback(self, enable: bool) -> None:
        self._ctrl_write(REQ_LOOPBACK, int(bool(enable)), 0)
        self._loopback = bool(enable)

    def _start_heartbeat(self):
        if self._heartbeat_thread is not None:
            return

        def loop():
            while not self._stop.wait(1.0):
                try:
                    self._ctrl_write(REQ_HEARTBEAT, 1, 0)
                except Exception:
                    pass

        self._heartbeat_thread = threading.Thread(target=loop, name="panda-hb", daemon=True)
        self._heartbeat_thread.start()

    def ensure_tx(self) -> None:
        if self._tx_ready:
            return
        self.set_safety_mode(SAFETY_ALLOUTPUT, 0)
        h = self.health()
        mode = h.get("safety_mode")
        if mode != SAFETY_ALLOUTPUT:
            raise PandaError(
                f"panda refused SAFETY_ALLOUTPUT (safety_mode={mode}, wanted {SAFETY_ALLOUTPUT}). "
                "This grey panda is running release firmware, which is RX-only. "
                "Use the CANable for TX or flash a debug/legacy panda firmware."
            )
        self._tx_ready = True

    # -------------------------------------------------------------- CAN tx/rx

    def _reader_loop(self):
        while not self._stop.is_set():
            try:
                data = self._dev.read(0x81, 16384, timeout=25)
            except Exception as e:
                if self._stop.is_set():
                    return
                if "timeout" in type(e).__name__.lower() or "Timeout" in type(e).__name__:
                    continue
                # USB disconnects / IO errors: back off briefly.
                time.sleep(0.05)
                continue
            if not data:
                continue
            raw = bytes(data)
            try:
                if self.protocol == "v4":
                    frames, self._overflow = parse_packets_v4(self._overflow + raw)
                else:
                    self._overflow = b""
                    frames = parse_packets_legacy(raw)
            except Exception:
                self._overflow = b""
                continue
            for addr, payload, _ext, bus_raw in frames:
                self._rxq.put((addr, payload, bus_raw))

    def recv(self, timeout: float | None = None, include_echo: bool = False):
        deadline = None if timeout is None else time.monotonic() + max(0.0, float(timeout))
        while True:
            if deadline is None:
                wait = None
            else:
                wait = max(0.0, deadline - time.monotonic())
                if wait == 0.0 and timeout and timeout > 0:
                    # queue.get(timeout=0) is non-blocking anyway
                    pass
            try:
                if deadline is None:
                    item = self._rxq.get()
                else:
                    item = self._rxq.get(timeout=max(0.0, wait) if wait and wait > 0 else 0.0)
            except queue.Empty:
                return None
            addr, payload, bus_raw = item
            flagged = bool(bus_raw & 0xC0)
            if flagged and not include_echo:
                continue
            bus_num = bus_raw & 0x07
            if self.channel is not None and bus_num != self.channel:
                if deadline is not None and time.monotonic() >= deadline:
                    return None
                continue
            return can.Message(arbitration_id=addr, data=payload,
                               is_extended_id=addr > 0x7FF, timestamp=time.perf_counter(),
                               check=False)

    def send(self, addr: int, dat: bytes, bus: int | None = None) -> None:
        self.ensure_tx()
        if bus is None:
            bus = self.channel if self.channel is not None else 0
        bus = int(bus) & 0x7
        if self.protocol == "v4":
            pkt = pack_packet_v4(int(addr), bytes(dat), bus)
        else:
            pkt = pack_packet_legacy(int(addr), bytes(dat), bus)
        try:
            written = self._dev.write(0x03, pkt, timeout=20)
            if isinstance(written, int) and written < len(pkt):
                self._dev.write(0x03, pkt[written:], timeout=20)
        except Exception as e:
            raise PandaError(f"panda CAN send failed: {e}") from e

    # -------------------------------------------------------------- lifecycle

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._stop.set()
        if self._reader_thread is not None:
            self._reader_thread.join(timeout=0.5)
        if self._heartbeat_thread is not None:
            self._heartbeat_thread.join(timeout=0.2)
        if self._loopback:
            try:
                self.set_loopback(False)
            except Exception:
                pass
        try:
            self.set_safety_mode(SAFETY_SILENT, 0)
        except Exception:
            pass
        try:
            import usb.util
            usb.util.release_interface(self._dev, 0)
            usb.util.dispose_resources(self._dev)
        except Exception:
            pass
        self._dev = None


class PandaBus:
    """python-can-like Bus facade over PandaDevice for zbench."""

    def __init__(self, channel=0, bitrate: int = 500000, serial: str | None = None):
        ch = None if channel in (None, "", "all") else int(channel)
        self.channel = ch
        self.bitrate = int(bitrate)
        self.device = PandaDevice(serial=serial, channel=ch, bitrate=bitrate)

    # python-can compatibility
    @property
    def channel_info(self):
        return f"panda bus {self.channel if self.channel is not None else 'all'}"

    def send(self, msg) -> None:
        self.device.send(msg.arbitration_id, bytes(msg.data))

    def recv(self, timeout: float | None = None):
        return self.device.recv(timeout=timeout)

    def shutdown(self) -> None:
        if self.device is not None:
            self.device.close()


def open_panda_bus(channel=0, bitrate: int = 500000, serial: str | None = None) -> PandaBus:
    return PandaBus(channel=channel, bitrate=bitrate, serial=serial)


def panda_selftest(channel=0, bitrate: int = 500000, serial: str | None = None,
                   timeout_s: float = 0.5) -> dict:
    """Open panda, set loopback, send one 0x7FF frame, look for its echo."""
    dev = PandaDevice(serial=serial, channel=channel, bitrate=bitrate)
    result = dev.info()
    try:
        dev.ensure_tx()
        result["tx_mode_ok"] = True
        dev.set_loopback(True)
        payload = bytes([0xDE, 0xAD, 0xBE, 0xEF])
        dev.send(0x7FF, payload)
        echo = None
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout_s:
            msg = dev.recv(timeout=0.05, include_echo=True)
            if msg is not None and msg.arbitration_id == 0x7FF and bytes(msg.data) == payload:
                echo = msg
                break
        result["echo_ok"] = echo is not None
        if echo is not None:
            result["echo"] = f"0x{echo.arbitration_id:03X}#{bytes(echo.data).hex().upper()}"
    except Exception as e:
        result["tx_mode_ok"] = False
        result["error"] = str(e)
        result["echo_ok"] = False
    finally:
        try:
            dev.set_loopback(False)
        except Exception:
            pass
        dev.close()
    return result
