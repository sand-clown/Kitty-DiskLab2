from __future__ import annotations

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from smart_descriptions import format_smart_tooltip, get_smart_description
from ui.smart_info_bubble import SmartInfoBubble, make_smart_info_button
from ui.smart_view_binding import (
    bind_smart_row_with_i18n,
    normalize_lang,
    refresh_smart_table_language,
    refresh_smart_widgets_language,
)


def _get_or_create_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1] or ["test"])
    return app


class TestSmartDescriptions(unittest.TestCase):
    def test_ata_and_nvme_descriptions_pl_en(self) -> None:
        pl_05 = get_smart_description("05", lang="pl")
        en_05 = get_smart_description("reallocated_sector_ct", lang="en")
        self.assertIn("Relokowane sektory", pl_05["title"])
        self.assertIn("Reallocated Sectors Count", en_05["title"])

        pl_nvme = get_smart_description("media_errors", lang="pl")
        en_nvme = get_smart_description("nvme_media_errors", lang="en")
        self.assertIn("integralności", pl_nvme["title"])
        self.assertIn("Media and Data Integrity Errors", en_nvme["title"])

    def test_unknown_attribute_fallback(self) -> None:
        info_pl = get_smart_description("241_custom_vendor_attr", lang="pl", fallback_label="241 Vendor Attr")
        info_en = get_smart_description("241_custom_vendor_attr", lang="en", fallback_label="241 Vendor Attr")
        self.assertEqual(info_pl["title"], "241 Vendor Attr")
        self.assertIn("241 Vendor Attr", info_pl["desc"])
        self.assertIn("241 Vendor Attr", info_en["desc"])

    def test_tooltip_contains_hint_and_extra(self) -> None:
        tip_pl = format_smart_tooltip("199", lang="pl", extra={"RAW": 3})
        tip_en = format_smart_tooltip("199", lang="en", extra={"RAW": 3})
        self.assertIn("UDMA", tip_pl)
        self.assertIn("RAW: 3", tip_pl)
        self.assertIn("chmurce", tip_pl)
        self.assertIn("UDMA", tip_en)
        self.assertIn("RAW: 3", tip_en)
        self.assertIn("bubble", tip_en)


class TestSmartInfoBubbleOffscreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _get_or_create_qapp()

    def setUp(self) -> None:
        self.tabs = QTabWidget()
        self.tab1 = QWidget()
        layout = QHBoxLayout(self.tab1)

        self.bubble = SmartInfoBubble(self.tab1)
        self.btn_q = QPushButton("?", self.tab1)
        self.btn_q.setFixedSize(20, 20)
        self.btn_q.clicked.connect(
            lambda: self.bubble.show_for_widget(self.btn_q, "05 Reallocated Sectors", "Opis testowy")
        )

        self.btn_other = QPushButton("Inny przycisk", self.tab1)
        layout.addWidget(self.btn_q)
        layout.addWidget(self.btn_other)

        self.tab2 = QWidget()
        QVBoxLayout(self.tab2).addWidget(QLabel("Druga zakładka"))

        self.tabs.addTab(self.tab1, "SMART")
        self.tabs.addTab(self.tab2, "Wykres")
        self.tabs.currentChanged.connect(lambda _idx: self.bubble.hide_bubble())
        self.tabs.show()
        self.app.processEvents()

    def tearDown(self) -> None:
        self.bubble.hide_bubble()
        self.tabs.close()
        self.app.processEvents()

    def test_open_toggle_click_outside_and_tab_switch(self) -> None:
        self.btn_q.click()
        self.app.processEvents()
        self.assertTrue(self.bubble.isVisible())

        # Kliknięcie na inny widżet spoza chmurki i przycisku '?' zamyka chmurkę
        press_other = QEvent(QEvent.Type.MouseButtonPress)
        self.bubble.eventFilter(self.btn_other, press_other)
        self.app.processEvents()
        self.assertFalse(self.bubble.isVisible())

        # Ponowne otwarcie i przełączenie zakładki zamyka chmurkę
        self.btn_q.click()
        self.app.processEvents()
        self.assertTrue(self.bubble.isVisible())

        self.tabs.setCurrentIndex(1)
        self.app.processEvents()
        self.assertFalse(self.bubble.isVisible())


class TestSmartViewBindingOffscreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _get_or_create_qapp()

    def test_normalize_lang(self) -> None:
        self.assertEqual(normalize_lang("pl"), "pl")
        self.assertEqual(normalize_lang("PL_PL"), "pl")
        self.assertEqual(normalize_lang("en"), "en")
        self.assertEqual(normalize_lang("en-US"), "en")
        self.assertEqual(normalize_lang(None), "pl")

    def test_bind_and_refresh_widgets_including_open_bubble(self) -> None:
        host = QWidget()
        lay = QHBoxLayout(host)
        bubble = SmartInfoBubble(host)

        name_lbl, btn, val_lbl = bind_smart_row_with_i18n(
            host,
            bubble,
            attr_key="05",
            display_name="05 Reallocated Sectors",
            raw_value="0",
            lang="pl",
        )
        lay.addWidget(name_lbl)
        lay.addWidget(btn)
        lay.addWidget(val_lbl)
        host.show()

        btn.click()
        bubble.show_for_widget(
            btn,
            str(btn.property("smart_title") or ""),
            str(btn.property("smart_desc") or ""),
            force_show=True,
        )
        self.app.processEvents()
        self.assertIn("Relokowane sektory", bubble._title_lbl.text())

        refresh_smart_widgets_language(host, bubble, "en")
        bubble.show_for_widget(
            btn,
            str(btn.property("smart_title") or ""),
            str(btn.property("smart_desc") or ""),
            force_show=True,
        )
        self.app.processEvents()
        self.assertIn("Reallocated Sectors Count", bubble._title_lbl.text())
        self.assertIn("Reallocated Sectors Count", str(btn.property("smart_title")))

        bubble.hide_bubble()
        host.close()
