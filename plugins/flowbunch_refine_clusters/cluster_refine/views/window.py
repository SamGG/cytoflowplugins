"""Main window: a grid of 3 x 4 dockable views and the control panel on one side."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QApplication, QDockWidget, QMainWindow, QWidget

from ..io import remove_autosave, write_autosave, write_result
from ..model.session import CLUSTERING, Session
from .common import Hub, palette
from .compare import CompareHeatmap
from .confusion import ConfusionView
from .control import LEFT, RIGHT, ControlPanel
from .heatmap import MedianHeatmap
from .parallel import ParallelView
from .pca import PcaView
from .plot2d import Plot2D
from .sizes import Sizes
from .tree import TreeView

CONTROL_WIDTH = 260
AUTOSAVE_DELAY = 1000              # ms after the last edit


class RefineWindow(QMainWindow):
    """Closes with a result: 'applied' (Apply) or 'cancelled' (Cancel, or the window closed). With a result
    path, the result is written there before `finished` is emitted."""
    finished = Signal(dict)

    def __init__(self, session: Session, result_path=None, autosave=None):
        super().__init__()
        self.s = session
        self.result_path = Path(result_path) if result_path else None
        self.result: dict | None = None
        self.hub = Hub()
        session.subscribe(self.hub.changed.emit)
        self.lut = palette()
        inp = session.inputs
        self.setWindowTitle("Refine clusters" + (f" - {inp.title}" if inp.title else ""))
        self.setDockNestingEnabled(True)

        names = inp.names
        emb = [a for e in inp.embeddings for a in e.axes]
        dr = (emb[0], emb[1]) if emb else (names[0], names[min(1, len(names) - 1)])

        def marker(i):
            return names[min(i, len(names) - 1)]

        def plot(x, y, colour="cluster"):
            p = Plot2D(session, self.hub, self.lut, x, y, colour)
            self.plots.append(p)
            return p

        self.plots: list[Plot2D] = []
        self.heatmap = MedianHeatmap(session, self.hub)
        self.sizes = Sizes(session, self.hub, self.lut)
        self.compare = CompareHeatmap(session, self.hub)
        self.pca = PcaView(session, self.hub, self.lut)
        self.confusion = ConfusionView(session, self.hub)
        self.tree = TreeView(session, self.hub, self.lut)
        self.parallel = ParallelView(session, self.hub, self.lut)
        views = [
            [("Minimum spanning tree", self.tree), ("Median heatmap", self.heatmap),
             ("2D plot 1", plot(marker(0), marker(1))), ("2D plot 2", plot(*dr))],
            [("Parallel coordinates", self.parallel),
             ("Comparison of the selected clusters", self.compare),
             ("2D plot 3", plot(*dr, "density")), ("2D plot 4", plot(marker(2), marker(3)))],
            [("Cluster sizes", self.sizes), ("Confusion matrix", self.confusion),
             ("PCA", self.pca), ("2D plot 5", plot(marker(4), marker(5)))]]
        self.plots[4].follow_pca(self.pca)       # the plot right of the PCA
        self.grid = [[self._dock(title, widget) for title, widget in row] for row in views]
        self.addDockWidget(RIGHT, self.grid[0][0])
        for c in range(1, 4):
            self.splitDockWidget(self.grid[0][c - 1], self.grid[0][c], Qt.Orientation.Horizontal)
        for c in range(4):
            for r in range(1, 3):
                self.splitDockWidget(self.grid[r - 1][c], self.grid[r][c], Qt.Orientation.Vertical)

        self.control = ControlPanel(session, self.hub)
        self.control_dock = self._dock("Controls", self.control)
        self.control_dock.setMinimumWidth(CONTROL_WIDTH - 40)
        self.addDockWidget(RIGHT, self.control_dock, Qt.Orientation.Horizontal)   # a full-height column
        self.control.dock_side.connect(self.dock_control)
        self.control.apply.connect(lambda: self.finish("applied"))
        self.control.cancel.connect(lambda: self.finish("cancelled"))

        edit = self.menuBar().addMenu("&Edit")
        self.edit_actions = {}
        for key, text, shortcut, fn in (
                ("undo", "&Undo", QKeySequence.StandardKey.Undo, self.control.undo),
                ("merge", "&Merge the selected clusters", "Ctrl+M", self.control.merge),
                ("new", "&New cluster from the selection", "Ctrl+N", self.control.new_cluster),
                ("unassign", "Un&assign the selection", QKeySequence.StandardKey.Delete, self.control.unassign)):
            a = QAction(text, self)
            a.setShortcut(QKeySequence(shortcut))
            a.triggered.connect(fn)
            edit.addAction(a)
            self.edit_actions[key] = a
            if key == "undo":
                edit.addSeparator()
        self.hub.changed.connect(self._edit_state)
        self._edit_state()

        # autosave of the working copy: after each edit, once things are quiet
        self.autosave_dir = Path(autosave) if autosave else None
        self._autosaved = False
        self.autosave_timer = QTimer(self, singleShot=True, interval=AUTOSAVE_DELAY)
        self.autosave_timer.timeout.connect(self.save_autosave)
        self.hub.changed.connect(lambda what: what == CLUSTERING and self.autosave_dir and self.autosave_timer.start())

        menu = self.menuBar().addMenu("&View")
        menu.addAction("Controls on the &left", lambda: self.dock_control(LEFT))
        menu.addAction("Controls on the &right", lambda: self.dock_control(RIGHT))
        menu.addSeparator()
        reset = QAction("Reset &layout", self)
        reset.triggered.connect(self.reset_layout)
        menu.addAction(reset)
        menu.addSeparator()
        self.full_screen = QAction("&Full screen", self, checkable=True)
        self.full_screen.setShortcut(QKeySequence("F11"))
        self.full_screen.setToolTip("The window takes the whole screen, without its menu (F11 again: back)")
        self.full_screen.toggled.connect(self.set_full_screen)
        menu.addAction(self.full_screen)
        self.addAction(self.full_screen)        # F11 works while the menu is hidden
        self._was_maximized = False
        self.show_tips = QAction("Show &tooltips", self, checkable=True)
        self.show_tips.setChecked(True)
        self.show_tips.setToolTip("Show the tooltips of the views and of the control panel")
        self.show_tips.toggled.connect(self.set_tooltips)
        menu.addAction(self.show_tips)
        self._tips_filter = None
        self._initial_state = None
        self.statusBar().showMessage(
            f"{inp.n:,} cells, {len(names)} markers, {len(session.present)} clusters")

    def _edit_state(self, *args) -> None:
        s = self.s
        self.edit_actions["undo"].setEnabled(s.can_undo())
        self.edit_actions["merge"].setEnabled(s.can_merge())
        self.edit_actions["new"].setEnabled(s.can_change_cells())
        self.edit_actions["unassign"].setEnabled(s.can_change_cells())
        last = s.undo_stack[-1].text if s.undo_stack else ""
        self.edit_actions["undo"].setText(f"&Undo {last}" if last else "&Undo")

    def save_autosave(self) -> None:
        """Write the working copy when it has edits; remove what this window wrote when they are all undone or
        another clustering is copied. An autosave found at the start is kept until an edit replaces it."""
        self.autosave_timer.stop()
        if not self.autosave_dir:
            return
        try:
            if self.s.edited:
                write_autosave(self.autosave_dir, **self.s.autosave_args())
                self._autosaved = True
            elif self._autosaved:
                remove_autosave(self.autosave_dir)
                self._autosaved = False
        except OSError as e:
            self.statusBar().showMessage(f"Autosave failed: {e}", 10_000)

    def _dock(self, title: str, widget) -> QDockWidget:
        d = QDockWidget(title, self)
        d.setObjectName(title)
        d.setWidget(widget)
        d.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable
                      | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        return d

    # ---- layout
    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._initial_state is None:
            self._initial_state = b""
            QTimer.singleShot(0, self._first_layout)

    def _first_layout(self) -> None:
        self.even_grid()
        self._initial_state = self.saveState()

    def even_grid(self) -> None:
        """Equal columns and rows (Qt gives a new split as much space as it can otherwise)."""
        width = max(self.width() - CONTROL_WIDTH, 400)
        height = max(self.height() - self.menuBar().height() - self.statusBar().height(), 300)
        self.resizeDocks([self.control_dock], [CONTROL_WIDTH], Qt.Orientation.Horizontal)
        self.resizeDocks(self.grid[0], [width // 4] * 4, Qt.Orientation.Horizontal)
        for c in range(4):
            self.resizeDocks([self.grid[r][c] for r in range(3)], [height // 3] * 3, Qt.Orientation.Vertical)

    def dock_control(self, side: Qt.DockWidgetArea) -> None:
        d = self.control_dock
        if d.isFloating():
            d.setFloating(False)
        if self.dockWidgetArea(d) != side:
            self.removeDockWidget(d)
            # the views live in the right area as columns: added horizontally, the panel becomes one more
            # column of full height instead of a row under them
            self.addDockWidget(side, d, Qt.Orientation.Horizontal)
            d.show()
            self.resizeDocks([d], [CONTROL_WIDTH], Qt.Orientation.Horizontal)

    def set_full_screen(self, on: bool) -> None:
        """Through the action self.full_screen (F11)."""
        if on:
            self._was_maximized = self.isMaximized()
            self.menuBar().hide()
            self.showFullScreen()
        else:
            self.menuBar().show()
            if self._was_maximized:
                self.showMaximized()
            else:
                self.showNormal()

    def set_tooltips(self, on: bool) -> None:
        """Without tooltips, an event filter drops them for the widgets of this window (detached views
        included)."""
        app = QApplication.instance()
        if on and self._tips_filter is not None:
            app.removeEventFilter(self._tips_filter)
            self._tips_filter = None
        elif not on and self._tips_filter is None:
            self._tips_filter = NoTips(self)
            app.installEventFilter(self._tips_filter)

    def reset_layout(self) -> None:
        for d in self.findChildren(QDockWidget):
            d.setFloating(False)
        if self._initial_state:
            self.restoreState(self._initial_state)

    # ---- end
    def finish(self, status: str) -> None:
        if self.result is not None:
            return
        if self.autosave_timer.isActive():
            self.save_autosave()
        if status == "applied":
            args = self.s.result()
            if self.autosave_dir:          # the caller removes it once the result is used
                args["settings"]["autosave"] = self.autosave_dir.as_posix()
            self.result = {"status": status, **args}
            if self.result_path:
                write_result(self.result_path, status, **args)
        else:
            self.result = {"status": "cancelled"}
            if self.result_path:
                write_result(self.result_path, "cancelled")
        self.finished.emit(self.result)
        self.close()

    def closeEvent(self, event) -> None:
        if self.result is None:
            self.finish("cancelled")
        self.set_tooltips(True)
        super().closeEvent(event)


class NoTips(QObject):
    """Drops the tooltip events of the widgets that belong to a window (its detached docks too)."""

    def __init__(self, window: QMainWindow):
        super().__init__(window)
        self.window = window

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.ToolTip and isinstance(obj, QWidget):
            w = obj
            while w is not None:
                if w is self.window:
                    return True
                w = w.parentWidget()
        return False
