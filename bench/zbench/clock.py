"""High-resolution clocks.

Python 3.10 on Windows has ~15.6 ms resolution for time.monotonic()/time.time().
time.perf_counter() uses QueryPerformanceCounter and is sub-millisecond, so all
scheduling and log timestamps go through these helpers.
"""
from __future__ import annotations

import time

now = time.perf_counter


class EpochClock:
    """High-resolution wall-clock epoch timestamps (for candump logs)."""

    __slots__ = ("_base",)

    def __init__(self) -> None:
        self._base = time.time() - time.perf_counter()

    def time(self) -> float:
        return self._base + time.perf_counter()
