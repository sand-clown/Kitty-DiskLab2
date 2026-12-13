from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from data_layer.models import DiskTileData
from i18n import Translator
from ui.smart_panel import SmartDetailPanel


def _badge_object_name(status: str) -> str:
    return {
        "HEALTHY": "BadgeHealthy",
        "WARNING": "BadgeWarning",
        "CRITICAL": "BadgeCritical",
    }.get(status, "BadgeUnknown")


class CompactDiskTile(QFrame):
    def __init__(
        self,
        disk: DiskTileData,
        selected: bool,
        tr: Translator,
        on_select_only: Callable[[str], None],
        on_select_and_scan: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.disk_path = disk.path
        self.on_select_only = on_select_only
        self.setObjectName("DiskTile")
        self.setProperty("selected", selected)
        self.setMaximumHeight(104)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(3)

        top = QHBoxLayout()
        lbl_dev = QLabel(f"<b>{disk.path}</b> <span style='color:#64748b'>({disk.bus})</span>")
        badge = QLabel(tr.t(f"status_{disk.health_status}"))
        badge.setObjectName(_badge_object_name(disk.health_status))
        top.addWidget(lbl_dev)
        top.addStretch()
        top.addWidget(badge)
        layout.addLayout(top)

        lbl_model = QLabel(disk.model)
        lbl_model.setObjectName("MutedLabel")
        layout.addWidget(lbl_model)

        bottom = QHBoxLayout()
        temp_str = f"{disk.temp_c}°C" if disk.temp_c is not None else "—"
        lbl_meta = QLabel(f"{disk.size_gb:.0f} GB · {temp_str} · {disk.health_score}/100")
        lbl_meta.setStyleSheet("font-size: 12px;")

        btn_scan = QPushButton(tr.t("btn_select_scan"))
        btn_scan.setObjectName("PrimaryBtn")
        btn_scan.setStyleSheet("padding: 3px 8px; font-size: 11px;")
        btn_scan.clicked.connect(lambda: on_select_and_scan(disk.path))

        bottom.addWidget(lbl_meta)
        bottom.addStretch()
        bottom.addWidget(btn_scan)
        layout.addLayout(bottom)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.on_select_only(self.disk_path)
        super().mousePressEvent(event)


class DisksTab(QWidget):
    def __init__(
        self,
        tr: Translator,
        on_select_device_only: Callable[[str], None],
        on_select_and_scan: Callable[[str], None],
        on_refresh_smart: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.tr = tr
        self.on_select_device_only = on_select_device_only
        self.on_select_and_scan = on_select_and_scan

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 10, 10, 10)
        root_layout.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 4, 0)
        left_layout.setSpacing(6)

        self.lbl_disks_title = QLabel()
        self.lbl_disks_title.setObjectName("TitleLabel")
        left_layout.addWidget(self.lbl_disks_title)

        self.tiles_scroll = QScrollArea()
        self.tiles_scroll.setWidgetResizable(True)
        self.tiles_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.tiles_scroll.setMinimumWidth(330)

        self.tiles_container = QWidget()
        self.tiles_layout = QVBoxLayout(self.tiles_container)
        self.tiles_layout.setContentsMargins(0, 0, 4, 0)
        self.tiles_layout.setSpacing(6)
        self.tiles_layout.addStretch()
        self.tiles_scroll.setWidget(self.tiles_container)
        left_layout.addWidget(self.tiles_scroll)

        self.smart_scroll = QScrollArea()
        self.smart_scroll.setWidgetResizable(True)
        self.smart_scroll.setFrameShape(QFrame.Shape.NoFrame)

        right_container = QWidget()
        right_layout = QVBoxLayout(right_container)
        right_layout.setContentsMargins(4, 0, 0, 0)
        self.smart_panel = SmartDetailPanel(tr=self.tr, on_refresh_smart=on_refresh_smart)
        right_layout.addWidget(self.smart_panel)
        self.smart_scroll.setWidget(right_container)

        splitter.addWidget(left_panel)
        splitter.addWidget(self.smart_scroll)
        splitter.setSizes([360, 820])
        root_layout.addWidget(splitter)

    def _clear_tiles(self) -> None:
        while self.tiles_layout.count() > 1:
            item = self.tiles_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def render(self, snap: dict[str, Any]) -> None:
        self.lbl_disks_title.setText(self.tr.t("disks_header"))
        selected: str | None = snap.get("selected_device")
        disks: list[DiskTileData] = snap.get("disks", [])

        self._clear_tiles()
        for disk in disks:
            tile = CompactDiskTile(
                disk=disk,
                selected=(disk.path == selected),
                tr=self.tr,
                on_select_only=self.on_select_device_only,
                on_select_and_scan=self.on_select_and_scan,
            )
            self.tiles_layout.insertWidget(self.tiles_layout.count() - 1, tile)

        self.smart_panel.render_report(selected_device=selected, report=snap.get("smart"))
