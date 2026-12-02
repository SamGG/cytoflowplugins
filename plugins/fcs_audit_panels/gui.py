"""GUI of the 'Audit FCS panels' tool."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox

from cytoflowgui.api import ToolPlugin


def _has_fcs(folder: Path, recursive: bool) -> bool:
    """Whether the folder holds a .fcs file (the subfolders too when recursive). Stops at the first."""
    if not recursive:
        return any(f.suffix.lower() == ".fcs" for f in folder.iterdir() if f.is_file())
    return any(name.lower().endswith(".fcs") for _, _, names in os.walk(folder) for name in names)


class FcsAuditPanelsTool(ToolPlugin):
    def build_ui(self):
        self.intro.setText(
            "Audit the channels, markers, ranges, amplifications and voltages of a batch of\n"
            "FCS files, and the instrument, before assembling them. Only the header is read.")

        last_dir = lambda: str(self.setting("last_fcs_dir", ""))  # noqa: E731
        self.fcs_dir = self.input_picker("fcs_dir")                # a folder, see [[inputs]]
        self.fcs_dir.start_dir = last_dir
        self.fcs_dir.edit.setPlaceholderText("folder holding the FCS files")
        self.recursive = QCheckBox("Search the subfolders too")
        self.voltage_tol = QDoubleSpinBox()
        self.voltage_tol.setRange(0, 100)
        self.voltage_tol.setDecimals(1)
        self.voltage_tol.setSingleStep(1)
        self.voltage_tol.setSuffix(" V")
        self.voltage_tol.setToolTip(
            "A detector is reported when its voltage differs by more than this between files.\n"
            "0 reports any difference.")

        self.audit_ranges = QCheckBox("Audit the channel ranges ($PnR)")
        self.audit_ranges.setChecked(False)
        self.audit_ranges.setToolTip(
            "Report the channels whose range differs between files.\n"
            "Switch it off when the ranges are known to differ and do not matter.")

        f = self.form                # the step label and comment rows are already there
        f.addRow("FCS folder:", self.fcs_dir)
        f.addRow("Subfolders:", self.recursive)
        f.addRow("Range audit:", self.audit_ranges)
        f.addRow("Voltage tolerance:", self.voltage_tol)

        self.fcs_dir.changed.connect(self._folder_changed)

    def _folder_changed(self, path: str):
        """Remember where the folder is: the next Browse starts in its parent."""
        p = Path(path)
        if p.is_dir():
            self.set_setting("last_fcs_dir", str(p.resolve().parent))

    def validate(self) -> str | None:
        """An error message shown to the user, or None when the parameters are valid."""
        path = self.fcs_dir.path()
        if not path or not Path(path).is_dir():
            return "Select an existing folder of FCS files."
        if not _has_fcs(Path(path), self.recursive.isChecked()):
            return "The selected folder contains no .fcs file."
        return None

    def collect_parameters(self) -> dict:
        """The parameters of the plugin (JSON-serialisable): the core adds the step context."""
        return {
            "fcs_dir": str(Path(self.fcs_dir.path()).resolve()),
            "recursive": self.recursive.isChecked(),
            "voltage_tol": float(self.voltage_tol.value()),
            "audit_ranges": self.audit_ranges.isChecked(),
        }

    def apply_parameters(self, p: dict) -> list[str]:
        """The inverse of collect_parameters: fills the form for Re-run. Returns warnings."""
        warns = []
        path = p.get("fcs_dir") or ""
        self.fcs_dir.edit.setText(path)
        if path and not Path(path).is_dir():
            warns.append(f"FCS folder not found: {path}")
        self.recursive.setChecked(bool(p.get("recursive")))
        self.audit_ranges.setChecked(bool(p.get("audit_ranges", True)))   # steps run before it audited them
        try:
            self.voltage_tol.setValue(float(p.get("voltage_tol") or 0))
        except (TypeError, ValueError):
            warns.append(f"Voltage tolerance not understood: {p.get('voltage_tol')!r}")
        return warns
