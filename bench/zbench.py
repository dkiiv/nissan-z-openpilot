#!/usr/bin/env python3
"""zbench entry point — Nissan Z (RZ34) EPS bench toolkit.

Run with --help for commands. From Windows, double-click or call zbench.cmd.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from zbench.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
