"""Mark inference windows so jpower energy can be attributed per window.

Usage inside your own pipeline:

    from markers import Markers
    mk = Markers()                      # writes to $JPOWER_MARKERS if set, else no-op
    for batch in batches:
        with mk.window("infer"):        # optional: boost=True toggles the inferboost governor
            run_model(batch)

Timestamps are time.monotonic() (CLOCK_MONOTONIC), the same clock jpower uses.
The rail monitors average over a few milliseconds, so make each window at least
about 100 ms long (group several inferences per window) for usable numbers.
"""
import os
import time
from contextlib import contextmanager

BOOST_PARAM = "/sys/module/inferboost/parameters/boost"


class Markers:
    def __init__(self, path=None, boost=False):
        path = path or os.environ.get("JPOWER_MARKERS")
        self._f = open(path, "a", buffering=1) if path else None
        self._boost = None
        if boost:
            # Requires write access to the module parameter.
            self._boost = open(BOOST_PARAM, "w", buffering=1)

    def _mark(self, kind, label):
        if self._f:
            self._f.write(f"{time.monotonic():.6f} {kind} {label}\n")

    def _set_boost(self, on):
        if self._boost:
            self._boost.seek(0)
            self._boost.write("1\n" if on else "0\n")

    @contextmanager
    def window(self, label="infer"):
        self._set_boost(True)
        try:
            self._mark("begin", label)
            try:
                yield
            finally:
                self._mark("end", label)
        finally:
            self._set_boost(False)

    def close(self):
        for f in (self._f, self._boost):
            if f:
                f.close()
