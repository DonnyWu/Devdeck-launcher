"""Scan results dialog: what was found, what's new, and what was skipped why.

The point of this dialog is that a folder never disappears silently. If a
project you expected isn't in the list, the reason is here.
"""
from __future__ import annotations

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QPushButton,
                               QTextEdit, QVBoxLayout)


def build_report(base_dir, result, readiness_by_name, new_names) -> str:
    lines = [f"Scan complete - {base_dir}", ""]

    projects = result.projects
    new_count = len(new_names)
    suffix = f" ({new_count} new)" if new_count else ""
    lines.append(f"Found {len(projects)} runnable "
                 f"{'project' if len(projects) == 1 else 'projects'}{suffix}")
    if not projects:
        lines.append("    (none)")
    for p in projects:
        mark = "+" if p.name in new_names else " "
        rd = readiness_by_name.get(p.name)
        # The reason already says what's wrong; prefixing "needs setup" too
        # makes the line long enough to need horizontal scrolling.
        status = "ready" if (rd is None or rd.ready) else rd.reason
        lines.append(f"  {mark} {p.name:<22} {p.type_label:<12} {status}")

    if result.skipped:
        lines += ["", f"Skipped {len(result.skipped)}"]
        for s in result.skipped:
            lines.append(f"    {s.name:<22} {s.reason}")

    return "\n".join(lines)


class ScanReportDialog(QDialog):
    def __init__(self, text: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Scan results")
        self.resize(720, 460)

        self.view = QTextEdit()
        self.view.setReadOnly(True)
        self.view.setPlainText(text)
        self.view.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        self.view.setLineWrapMode(QTextEdit.NoWrap)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        copy_btn = QPushButton("Copy")
        copy_btn.clicked.connect(self._copy)
        buttons.addButton(copy_btn, QDialogButtonBox.ActionRole)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.view)
        layout.addWidget(buttons)

    def _copy(self) -> None:
        self.view.selectAll()
        self.view.copy()
        cursor = self.view.textCursor()
        cursor.clearSelection()
        self.view.setTextCursor(cursor)
