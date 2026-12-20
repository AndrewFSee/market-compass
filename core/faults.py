"""Python tracebacks for native crashes of the long-running hub process.

A crash inside the interpreter or a compiled package (access violation) kills Streamlit
without a Python error, and its console output is gone with the window. faulthandler
writes every thread's stack to a file at that moment; this keeps that file open for the
life of the process. Each process start adds one header line, so the log stays small.
"""
from __future__ import annotations

import faulthandler
import os
from datetime import datetime
from pathlib import Path


def enable(path: Path) -> bool:
    """Send fatal-error tracebacks of this process to *path* (appended). Once per process:
    the open file is kept on the faulthandler module, so a rerun or a reload of this module
    doesn't open it again. Returns True when it was enabled by this call."""
    if getattr(faulthandler, "_hub_file", None) is not None:
        return False
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a", encoding="utf-8")  # noqa: SIM115 - must stay open while the handler is on
    f.write(f"--- hub pid {os.getpid()} started {datetime.now():%Y-%m-%d %H:%M:%S} ---\n")
    f.flush()
    faulthandler.enable(file=f, all_threads=True)
    faulthandler._hub_file = f
    return True
