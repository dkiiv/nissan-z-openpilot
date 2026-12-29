#!/usr/bin/env python3
"""Flash the F4 (grey) panda firmware built from ~/projects/panda (e462c34d).

Assumes the panda is in bootstub mode (PID 0xddee) or Panda().flash()
will enter it itself. Builds first with:
  export PATH="$HOME/opt/arm-gnu-toolchain-14.2.rel1-darwin-arm64-arm-none-eabi/bin:$PATH"
  .venv/bin/scons -j8 board/obj/panda.bin.signed board/obj/bootstub.panda.bin
  SETLEN=1 .venv/bin/python crypto/sign.py board/obj/panda.bin board/obj/panda.bin.signed certs/debug
Then: PYTHONPATH=. .venv/bin/python bench/panda_flash.py
See bench/PANDA.md.
"""
from panda import Panda

with Panda(cli=False) as p:
    print("before: bootstub =", p.bootstub, "| version =", p.get_version(), "| mcu =", p.get_mcu_type())
    p.flash()
    print("flash() returned")

with Panda(cli=False) as p:
    print("after:  bootstub =", p.bootstub)
    print("after:  type =", p.get_type())
    print("after:  version =", p.get_version())
    print("after:  packets (health, can, can_health) =", p.get_packets_versions())
    print("after:  mcu =", p.get_mcu_type())
    print("after:  usb serial =", p.get_usb_serial())
    print("after:  up_to_date =", p.up_to_date())
    print("after:  health =", p.health())
