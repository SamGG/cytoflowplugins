"""Entry point for Python callers: open an input folder, return what the user decided."""
from __future__ import annotations

import sys
import time

from .io import read_inputs


def _log(text: str) -> None:
    print(f"cluster_refine: {text}", file=sys.stderr, flush=True)


def browse(input_dir, result=None) -> dict:
    """Open the window on an input folder (see write_inputs) and wait until it is closed.

    Returns {"status": "applied", "codes", "source", "labels", "history", "settings"} or
    {"status": "cancelled"}. With `result`, a path, the same is written there (see FORMAT.md). Works with
    or without a running Qt application."""
    from PySide6.QtCore import QEventLoop
    from PySide6.QtWidgets import QApplication

    from .model.session import Session
    from .views.window import RefineWindow

    app = QApplication.instance() or QApplication([sys.argv[0] if sys.argv else "cluster_refine"])
    t0 = time.perf_counter()
    _log(f"reading {input_dir}")
    inputs = read_inputs(input_dir)
    _log(f"{inputs.n:,} cells, {len(inputs.markers)} markers; computing the statistics")
    session = Session(inputs)
    window = RefineWindow(session, result)
    window.resize(1600, 1000)
    window.showMaximized()
    _log(f"ready in {time.perf_counter() - t0:.1f} s")
    loop = QEventLoop()
    window.finished.connect(lambda r: loop.quit())
    loop.exec()
    app.processEvents()
    _log(window.result["status"])
    return window.result
