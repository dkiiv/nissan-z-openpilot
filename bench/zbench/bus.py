"""CAN adapter plumbing for zbench.

Works with:
  * Windows + CANable/candleLight (gs_usb over WinUSB, libusb via pyusb)
  * comma.ai panda / grey panda (direct USB protocol, no openpilot needed)
  * Linux / WSL + SocketCAN (can0, kernel gs_usb or any adapter)
  * python-can "virtual" bus for tests / dry runs
"""
from __future__ import annotations

import os
import sys


def prepare_platform():
    """Import python-can, making libusb findable on Windows if libusb_package exists."""
    if sys.platform.startswith("win"):
        try:
            import libusb_package  # type: ignore
            d = os.path.dirname(str(libusb_package.__file__ or ""))
            paths = os.environ.get("PATH", "").split(os.pathsep)
            if d and d not in paths:
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
        except Exception:
            pass
    import can
    return can


def default_interface() -> str:
    return "gs_usb" if sys.platform.startswith("win") else "socketcan"


def normalize_interface(interface: str | None) -> str:
    if interface is None:
        return default_interface()
    i = interface.strip().lower()
    if i in ("panda", "grey_panda", "grey-panda", "comma_panda", "comma"):
        return "panda"
    return i


def default_channel(interface: str):
    interface = normalize_interface(interface)
    if interface == "gs_usb":
        return 0
    if interface == "panda":
        return 0
    if interface == "virtual":
        return "zbench"
    return "can0"


def open_bus(interface: str | None = None, channel=None, bitrate: int = 500000):
    """Open a bus with sensible platform defaults (python-can or panda)."""
    interface = normalize_interface(interface)
    if channel is None:
        channel = default_channel(interface)
    if interface == "panda":
        from .panda import open_panda_bus
        ch = None if channel in (None, "", "all") else int(channel)
        return open_panda_bus(channel=ch, bitrate=int(bitrate))

    can = prepare_platform()

    if interface == "gs_usb":
        try:
            channel = int(channel)
        except (TypeError, ValueError):
            pass
        kwargs = {"interface": interface, "channel": channel, "bitrate": int(bitrate)}
    elif interface in ("socketcan", "virtual"):
        kwargs = {"interface": interface, "channel": str(channel)}
    else:
        kwargs = {"interface": interface, "channel": channel, "bitrate": int(bitrate)}

    return can.Bus(**kwargs)


def list_gs_usb_devices() -> list[dict]:
    """Scan USB for gs_usb adapters (CANable/candleLight, etc.)."""
    prepare_platform()
    out = []
    try:
        import usb.core
        import libusb_package  # type: ignore
        backend = libusb_package.get_libusb1_backend()
        devs = usb.core.find(find_all=True, idVendor=0x1D50, idProduct=0x606F, backend=backend) or []
        for d in devs:
            try:
                product = d.product
            except Exception:
                product = "?"
            try:
                serial = d.serial_number
            except Exception:
                serial = "?"
            out.append({
                "bus": getattr(d, "bus", None),
                "address": getattr(d, "address", None),
                "product": product,
                "serial": serial,
            })
    except Exception:
        pass
    return out


def gs_usb_loopback(test_id: int = 0x7FF, bitrate: int = 500000, timeout_ms: int = 500) -> dict:
    """Send one harmless test frame in CANable loopback mode and check the echo."""
    prepare_platform()
    from gs_usb.gs_usb import GsUsb
    from gs_usb.gs_usb_frame import GsUsbFrame
    from gs_usb.constants import GS_CAN_MODE_LOOP_BACK

    devs = GsUsb.scan()
    if not devs:
        raise RuntimeError("no gs_usb adapter found")
    dev = devs[0]
    payload = [0xDE, 0xAD, 0xBE, 0xEF, 0, 0, 0, 0]
    result = {
        "fclk_hz": dev.device_capability.fclk_can,
        "feature_flags": hex(dev.device_capability.feature),
        "set_bitrate_ok": bool(dev.set_bitrate(bitrate)),
    }
    dev.start(flags=GS_CAN_MODE_LOOP_BACK)
    try:
        dev.send(GsUsbFrame(can_id=test_id, data=payload))
        rx = GsUsbFrame()
        ok = dev.read(rx, timeout_ms=timeout_ms)
        result["echo_ok"] = bool(ok)
        if ok:
            result["echo_id"] = f"0x{rx.arbitration_id:03X}"
            result["echo_data"] = " ".join(f"{b:02X}" for b in rx.data[:rx.can_dlc])
    finally:
        dev.stop()
    return result


def list_panda_usb_devices() -> list[dict]:
    try:
        from .panda import list_panda_devices
        return list_panda_devices()
    except Exception:
        return []


def describe_environment() -> dict:
    can = prepare_platform()
    info = {
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "python_can": getattr(can, "__version__", "?"),
        "default_interface": default_interface(),
        "default_channel": default_channel(default_interface()),
        "gs_usb_devices": list_gs_usb_devices(),
        "panda_devices": list_panda_usb_devices(),
    }
    try:
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        import pygame
        info["pygame"] = getattr(pygame, "__version__", "?")
    except Exception:
        info["pygame"] = None
    if sys.platform.startswith("linux"):
        netdir = "/sys/class/net"
        try:
            info["net_interfaces"] = sorted(os.listdir(netdir))
        except OSError:
            pass
    return info
