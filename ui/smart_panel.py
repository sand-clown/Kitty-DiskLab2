from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from data_layer.models import SmartReportData
from i18n import Translator
from smart_descriptions import get_smart_description
from ui.smart_info_bubble import SmartInfoBubble


def _badge_object_name(status: str) -> str:
    return {
        "HEALTHY": "BadgeHealthy",
        "WARNING": "BadgeWarning",
        "CRITICAL": "BadgeCritical",
    }.get(status, "BadgeUnknown")


def _flag_style(tr: Translator, flag: str) -> tuple[str, QColor, QColor]:
    if flag == "CRIT":
        return (tr.t("flag_CRIT"), QColor("#fee2e2"), QColor("#991b1b"))
    if flag == "WARN":
        return (tr.t("flag_WARN"), QColor("#fef3c7"), QColor("#92400e"))
    return (tr.t("flag_OK"), QColor("#dcfce7"), QColor("#166534"))


class SmartDetailPanel(QWidget):
    """Panel S.M.A.R.T. z opisami otwieranymi kliknięciem '?' w kolumnie stanu."""

    def __init__(
        self,
        tr: Translator,
        on_refresh_smart: Callable[[str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.tr = tr
        self.on_refresh_smart = on_refresh_smart
        self._current_device: str | None = None
        self.info_bubble = SmartInfoBubble(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        header_row = QHBoxLayout()
        self.lbl_title = QLabel()
        self.lbl_title.setObjectName("TitleLabel")
        self.badge_status = QLabel()
        self.badge_status.setObjectName("BadgeUnknown")
        self.btn_refresh = QPushButton()
        self.btn_refresh.clicked.connect(self._handle_refresh)
        if self.on_refresh_smart is None:
            self.btn_refresh.hide()

        header_row.addWidget(self.lbl_title)
        header_row.addWidget(self.badge_status)
        header_row.addStretch()
        header_row.addWidget(self.btn_refresh)
        layout.addLayout(header_row)

        id_card = QFrame()
        id_card.setObjectName("PanelCard")
        id_layout = QVBoxLayout(id_card)
        id_layout.setContentsMargins(10, 8, 10, 8)
        id_layout.setSpacing(4)

        self.lbl_identity = QLabel()
        self.lbl_identity.setWordWrap(True)
        self.lbl_sub_identity = QLabel()
        self.lbl_sub_identity.setObjectName("MutedLabel")
        self.lbl_sub_identity.setWordWrap(True)
        self.lbl_reasons = QLabel()
        self.lbl_reasons.setWordWrap(True)

        id_layout.addWidget(self.lbl_identity)
        id_layout.addWidget(self.lbl_sub_identity)
        id_layout.addWidget(self.lbl_reasons)
        layout.addWidget(id_card)

        self.kpi_container = QWidget()
        self.kpi_grid = QGridLayout(self.kpi_container)
        self.kpi_grid.setContentsMargins(0, 0, 0, 0)
        self.kpi_grid.setSpacing(6)
        layout.addWidget(self.kpi_container)

        self.err_card = QFrame()
        self.err_card.setObjectName("PanelCard")
        err_layout = QVBoxLayout(self.err_card)
        err_layout.setContentsMargins(10, 6, 10, 6)
        err_layout.setSpacing(2)
        self.lbl_err_title = QLabel()
        self.lbl_err_title.setStyleSheet("font-size: 12px;")
        self.lbl_err_body = QLabel()
        self.lbl_err_body.setObjectName("MutedLabel")
        self.lbl_err_body.setStyleSheet("font-family: monospace; font-size: 11px;")
        self.lbl_err_body.setWordWrap(True)
        err_layout.addWidget(self.lbl_err_title)
        err_layout.addWidget(self.lbl_err_body)
        self.err_card.hide()
        layout.addWidget(self.err_card)

        self.table = QTableWidget(0, 5)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setMinimumHeight(280)
        layout.addWidget(self.table, stretch=1)

    def _handle_refresh(self) -> None:
        if self.on_refresh_smart and self._current_device:
            self.on_refresh_smart(self._current_device)

    def _clear_kpi(self) -> None:
        while self.kpi_grid.count():
            item = self.kpi_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _current_lang(self) -> str:
        lang = getattr(self.tr, "lang", None) or getattr(self.tr, "current_lang", None) or "pl"
        return "en" if str(lang).strip().lower().startswith("en") else "pl"

    def _make_state_cell(
        self,
        attr_key: str,
        attr_name: str,
        flag_label: str,
        bg_color: QColor,
        fg_color: QColor,
    ) -> QWidget:
        lang = self._current_lang()
        info = get_smart_description(attr_key, lang=lang, fallback_label=attr_name)

        cell = QWidget(self.table)
        lay = QHBoxLayout(cell)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(6)

        state_lbl = QLabel(flag_label, cell)
        state_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        state_lbl.setStyleSheet(
            f"background-color: {bg_color.name()}; color: {fg_color.name()}; "
            "border-radius: 4px; padding: 2px 6px; font-weight: 600;"
        )

        q_btn = QPushButton("?", cell)
        q_btn.setFixedSize(22, 22)
        q_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        q_btn.setProperty("smart_key", str(attr_key))
        q_btn.setProperty("smart_title", info["title"])
        q_btn.setProperty("smart_desc", info["desc"])
        q_btn.setProperty("smart_fallback_label", attr_name)

        q_btn.clicked.connect(
            lambda _checked=False, b=q_btn: self.info_bubble.show_for_widget(
                b,
                str(b.property("smart_title") or ""),
                str(b.property("smart_desc") or ""),
            )
        )

        lay.addWidget(state_lbl)
        lay.addWidget(q_btn)
        return cell

    def render_report(self, selected_device: str | None, report: SmartReportData | None) -> None:
        self.info_bubble.hide_bubble()
        self._current_device = selected_device
        self.lbl_title.setText(self.tr.t("smart_header"))
        self.btn_refresh.setText(self.tr.t("btn_refresh_smart"))
        self.lbl_err_title.setText(f"<b>{self.tr.t('nvme_err_log_title')}</b>")
        self.table.setHorizontalHeaderLabels(
            [
                self.tr.t("col_key"),
                self.tr.t("col_name"),
                self.tr.t("col_value"),
                self.tr.t("col_norm"),
                self.tr.t("col_flag"),
            ]
        )

        if report is None:
            self.badge_status.setText(self.tr.t("status_UNKNOWN"))
            self.badge_status.setObjectName("BadgeUnknown")
            self.badge_status.style().polish(self.badge_status)
            self.lbl_identity.setText(self.tr.t("smart_no_data"))
            self.lbl_sub_identity.setText("")
            self.lbl_reasons.setText("")
            self._clear_kpi()
            self.err_card.hide()
            self.table.setRowCount(0)
            return

        status_text = self.tr.t(f"status_{report.status}")
        self.badge_status.setText(f"{status_text} · {report.score}/100")
        self.badge_status.setObjectName(_badge_object_name(report.status))
        self.badge_status.style().polish(self.badge_status)

        id_parts = [f"<b>{report.device_path}</b>"]
        if report.model:
            id_parts.append(f"<b>{report.model}</b>")
        if report.protocol:
            id_parts.append(f"[{report.protocol}]")
        self.lbl_identity.setText("  ·  ".join(id_parts))

        sub_parts = []
        if report.serial:
            sub_parts.append(f"{self.tr.t('id_serial')}: {report.serial}")
        if report.firmware:
            sub_parts.append(f"{self.tr.t('id_fw')}: {report.firmware}")
        if report.sector_info:
            sub_parts.append(f"{self.tr.t('id_sectors')}: {report.sector_info}")
        if report.temp_limits:
            sub_parts.append(report.temp_limits)
        if report.self_test_info:
            sub_parts.append(f"{self.tr.t('id_selftest')}: {report.self_test_info}")
        self.lbl_sub_identity.setText("  |  ".join(sub_parts))

        if report.reasons:
            items_html = "".join(
                f"<div style=\"margin-top: 3px;\">• {r}</div>" for r in report.reasons
            )
            self.lbl_reasons.setText(
                f"<b>{self.tr.t('smart_reasons')}:</b>{items_html}"
            )
        else:
            self.lbl_reasons.setText("")

        self._clear_kpi()
        for idx, (k, v) in enumerate(report.metrics.items()):
            card = QFrame()
            card.setObjectName("PanelCard")
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(8, 5, 8, 5)
            c_lay.setSpacing(1)
            lbl_k = QLabel(k)
            lbl_k.setObjectName("MutedLabel")
            lbl_k.setStyleSheet("font-size: 11px;")
            lbl_v = QLabel(f"<b>{v}</b>")
            lbl_v.setStyleSheet("font-size: 13px;")
            c_lay.addWidget(lbl_k)
            c_lay.addWidget(lbl_v)
            self.kpi_grid.addWidget(card, idx // 4, idx % 4)

        if report.error_log_entries:
            self.lbl_err_body.setText("\n".join(report.error_log_entries))
            self.err_card.show()
        else:
            self.err_card.hide()

        self.table.setRowCount(len(report.attributes))
        for row_idx, attr in enumerate(report.attributes):
            flag_label, bg_color, fg_color = _flag_style(self.tr, attr.flag)

            key_item = QTableWidgetItem(attr.key)
            name_item = QTableWidgetItem(attr.name)
            name_item.setData(Qt.ItemDataRole.UserRole, attr.key)
            val_item = QTableWidgetItem(attr.value)
            val_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            norm_item = QTableWidgetItem(attr.normalized)
            norm_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            self.table.setItem(row_idx, 0, key_item)
            self.table.setItem(row_idx, 1, name_item)
            self.table.setItem(row_idx, 2, val_item)
            self.table.setItem(row_idx, 3, norm_item)

            state_cell = self._make_state_cell(
                attr_key=attr.key,
                attr_name=attr.name,
                flag_label=flag_label,
                bg_color=bg_color,
                fg_color=fg_color,
            )
            self.table.setCellWidget(row_idx, 4, state_cell)
