# Grey panda — flashing, verification, and Z1 harness use

Flashed and verified 2026-12-28 on the MacBook Pro (USB serial
`06001f800f51363038363036`, STM32F4). Panda is **not** connected to CAN
until the Z1 gateway-bypass harness is installed in the 2026 Z.

## Current firmware

- `DEV-e462c34d-DEBUG` — last upstream F4 build (`commaai/panda` commit
  `e462c34d`, June 2025; master is STM32H7-only now). Grey panda confirmed
  (`type=02`), packet versions `(16, 4, 5)`, `up_to_date() = True`.
- DEBUG build: `SAFETY_ALLOUTPUT` TX possible. A RELEASE flash would be
  RX-only — reflash DEBUG before any steer-frame TX test.
- The previous firmware accepted USB writes (reset worked) but returned
  zero-length control reads (no version/health/packets). The bootstub
  underneath was intact (`v1.0.0-DEV-46667347-DEBUG`); entering the
  bootstub (vendor control write `0xD1`, value 1; PID `0xddcc` →
  `0xddee`) and flashing over it fixed it.

## Rebuild / reflash (macOS, Apple silicon)

```bash
cd ~/projects/panda && git checkout e462c34d   # full clone; depth-1 fetch by SHA fails
UV_PROJECT_ENVIRONMENT="$PWD/.venv" uv sync --all-extras   # Python 3.12, pinned opendbc
uv pip install --python .venv/bin/python libusb-package
cp .venv/lib/python3.12/site-packages/libusb_package/libusb-1.0.dylib \
   .venv/lib/python3.12/site-packages/usb1/   # else Panda.list() -> FileNotFoundError

# ARM toolchain with newlib (brew arm-none-eabi-gcc alone lacks stdint.h;
# gcc-arm-embedded cask needs sudo). ARM GNU Toolchain 14.2 tarball:
# https://armkeil.blob.core.windows.net/developer/Files/downloads/gnu/14.2.rel1/binrel/
#   arm-gnu-toolchain-14.2.rel1-darwin-arm64-arm-none-eabi.tar.xz  -> extract to ~/opt
export PATH="$HOME/opt/arm-gnu-toolchain-14.2.rel1-darwin-arm64-arm-none-eabi/bin:$PATH"
.venv/bin/scons -j8 board/obj/panda.bin.signed board/obj/bootstub.panda.bin
# scons signing invokes system python3 (no Crypto) and fails — sign manually:
SETLEN=1 .venv/bin/python crypto/sign.py board/obj/panda.bin board/obj/panda.bin.signed certs/debug

PYTHONPATH=. .venv/bin/python bench/panda_flash.py
```

## Verify (no CAN wiring)

```bash
# zbench panda backend (bench/zbench/panda.py, pyusb only — no openpilot needed)
# needs a venv with python-can + pyusb + libusb-package; copy libusb-1.0.dylib
# from libusb_package into site-packages/usb/ (and usb1/ if using panda python)
cd bench && python zbench.py panda-test --yes
# grey panda, v4 protocol, tx_mode_ok + echo_ok (0x7FF#DEADBEEF). Verified 2026-12-28.
python zbench.py capture --interface panda --duration 3   # 0 frames, no CAN attached — correct
# Standalone alternative via the panda Python package:
#   PYTHONPATH=. .venv/bin/python bench/panda_bench_test.py
```

## With the Z1 harness in the car (2026 Z)

- Grey panda plugs into the Z1 harness's secondary OBD-II socket
  (SKU Z1-83905); pins 6/14 = Vehicle CAN-H/L. Power from USB.
  Panda bus 0 = OBD port, 500 kbps.
- Listen-only first (prefer zbench — it has a panda backend):
  ```bash
  cd bench && python zbench.py capture --interface panda --duration 30 --out logs/z_capture.log
  python zbench.py analyze logs/z_capture.log
  ```
  `bench/panda_capture.py` is a standalone equivalent via the panda Python package.
- No extra 120 Ω termination on the live bus. Wheels off ground /
  ignition-on posture for any later injection test.
