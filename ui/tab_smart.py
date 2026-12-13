from typing import Any

from PySide6.QtWidgets import QVBoxLayout, QWidget

from i18n import Translator
from ui.smart_panel import SmartDetailPanel


class SmartTab(QWidget):
    def __init__(self, tr: Translator, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        self.panel = SmartDetailPanel(tr=tr)
        layout.addWidget(self.panel)

    def render(self, snap: dict[str, Any]) -> None:
        self.panel.render_report(
            selected_device=snap.get("selected_device"),
            report=snap.get("smart"),
        )
