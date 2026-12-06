"""Entry point for Python callers: open an input folder, return what the user decided."""
from __future__ import annotations

import sys
import time

from .io import read_autosave, read_inputs


def _log(text: str) -> None:
    print(f"cluster_refine: {text}", file=sys.stderr, flush=True)


def ask_resume(doc: dict) -> bool:
    from PySide6.QtWidgets import QMessageBox

    edits = doc["history"]
    last = f"\nThe last one: {edits[-1]}." if edits else ""
    text = (f"Edits of {doc['source']} were saved on {doc.get('saved_at', '?').replace('T', ' ')} (UTC) and not "
            f"applied: {len(edits)} edits.{last}\n\nResume them? (They cannot be undone one by one.)")
    return QMessageBox.question(None, "Refine clusters", text) == QMessageBox.StandardButton.Yes


def browse(input_dir, result=None, autosave=None, resume: bool | None = None) -> dict:
    """Open the window on an input folder (see write_inputs) and wait until it is closed.

    Returns {"status": "applied", "codes", "source", "labels", "history", "settings"} or
    {"status": "cancelled"}. With `result`, a path, the same is written there (see FORMAT.md). With
    `autosave`, a folder, the working copy is saved there after the edits; when it holds edits of the same
    cells, they are resumed if `resume` is True, ignored if False, and the user is asked if None. The autosave
    is kept after Apply: the caller removes it once the result is used. Works with or without a running Qt
    application."""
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
    doc = read_autosave(autosave) if autosave else None
    if doc is not None and session.can_resume(doc) and doc["history"]:
        if resume is None:
            resume = ask_resume(doc)
        if resume:
            session.resume(doc)
            _log(f"resumed {len(doc['history'])} edits of {doc['source']}")
    window = RefineWindow(session, result, autosave)
    window.resize(1600, 1000)
    window.showMaximized()
    _log(f"ready in {time.perf_counter() - t0:.1f} s")
    loop = QEventLoop()
    window.finished.connect(lambda r: loop.quit())
    loop.exec()
    app.processEvents()
    _log(window.result["status"])
    return window.result
