"""Main window: a grid of 3 x 4 dockable views and the control panel on one side."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QDockWidget, QMainWindow

from ..io import write_result
from ..model.session import Session
from .common import Hub, coming, palette
from .control import LEFT, RIGHT, ControlPanel
from .heatmap import MedianHeatmap
from .plot2d import Plot2D
from .sizes import Sizes

CONTROL_WIDTH = 260


class RefineWindow(QMainWindow):
    """Closes with a result: 'applied' (Apply) or 'cancelled' (Cancel, or the window closed). With a result
    path, the result is written there before `finished` is emitted."""
    finished = Signal(dict)

    def __init__(self, session: Session, result_path=None):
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
        views = [
            [("Minimum spanning tree", coming("Minimum spanning tree")), ("Median heatmap", self.heatmap),
             ("2D plot 1", plot(marker(0), marker(1))), ("2D plot 2", plot(*dr))],
            [("Parallel coordinates", coming("Parallel coordinates and violins")),
             ("Differential medians", coming("Differential medians of the selected clusters")),
             ("2D plot 3", plot(*dr, "density")), ("2D plot 4", plot(marker(2), marker(3)))],
            [("Cluster sizes", self.sizes), ("Confusion matrix", coming("Confusion matrix")),
             ("PCA", coming("PCA of the selected clusters")), ("2D plot 5", plot(marker(4), marker(5)))]]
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
        self.addDockWidget(LEFT, self.control_dock)
        self.control.dock_side.connect(self.dock_control)
        self.control.apply.connect(lambda: self.finish("applied"))
        self.control.cancel.connect(lambda: self.finish("cancelled"))

        menu = self.menuBar().addMenu("&View")
        menu.addAction("Controls on the &left", lambda: self.dock_control(LEFT))
        menu.addAction("Controls on the &right", lambda: self.dock_control(RIGHT))
        menu.addSeparator()
        reset = QAction("Reset &layout", self)
        reset.triggered.connect(self.reset_layout)
        menu.addAction(reset)
        self._initial_state = None
        self.statusBar().showMessage(
            f"{inp.n:,} cells, {len(names)} markers, {len(session.present)} clusters")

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

    def reset_layout(self) -> None:
        for d in self.findChildren(QDockWidget):
            d.setFloating(False)
        if self._initial_state:
            self.restoreState(self._initial_state)

    # ---- end
    def finish(self, status: str) -> None:
        if self.result is not None:
            return
        if status == "applied":
            args = self.s.result()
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
        super().closeEvent(event)
