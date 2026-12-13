from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton, QTableWidget, QWidget

from smart_descriptions import get_smart_description
from ui.smart_info_bubble import SmartInfoBubble, make_smart_info_button


def normalize_lang(lang: str | None) -> str:
    return "en" if str(lang or "pl").strip().lower().startswith("en") else "pl"


def resolve_app_lang(store: Any = None, translator: Any = None, fallback: str = "pl") -> str:
    for candidate in (
        getattr(translator, "lang", None) if translator is not None else None,
        getattr(translator, "current_lang", None) if translator is not None else None,
        getattr(store, "lang", None) if store is not None else None,
        store.snapshot_for_ui().get("lang") if store is not None and hasattr(store, "snapshot_for_ui") else None,
    ):
        if candidate:
            return normalize_lang(str(candidate))
    return normalize_lang(fallback)


def apply_smart_descriptions_to_button(
    btn: QPushButton,
    attr_key: str | int,
    *,
    lang: str = "pl",
    fallback_label: str | None = None,
) -> dict[str, str]:
    """Aktualizuje dane opisu w właściwościach przycisku '?' bez pokazywania dodatkowego tooltipa po najechaniu."""
    use_lang = normalize_lang(lang)
    info = get_smart_description(attr_key, lang=use_lang, fallback_label=fallback_label)
    btn.setToolTip("")
    btn.setProperty("smart_key", str(attr_key))
    btn.setProperty("smart_title", info["title"])
    btn.setProperty("smart_desc", info["desc"])
    btn.setProperty("smart_fallback_label", fallback_label or "")
    return info


def _refresh_open_bubble_content(
    bubble: SmartInfoBubble | None,
    anchor: QPushButton,
    info: dict[str, str],
) -> None:
    if bubble is None or getattr(bubble, "_anchor_widget", None) is not anchor:
        return
    if bubble.isVisible():
        bubble.show_for_widget(anchor, info["title"], info["desc"], force_show=True)


def bind_smart_row_with_i18n(
    parent: QWidget,
    bubble: SmartInfoBubble,
    attr_key: str,
    display_name: str,
    raw_value: str,
    *,
    lang: str = "pl",
) -> tuple[QLabel, QPushButton, QLabel]:
    use_lang = normalize_lang(lang)
    info = get_smart_description(attr_key, lang=use_lang, fallback_label=display_name)

    name_lbl = QLabel(display_name, parent)
    name_lbl.setProperty("smart_key", attr_key)
    name_lbl.setProperty("smart_fallback_label", display_name)

    btn = make_smart_info_button(info["title"], info["desc"], bubble, parent)
    apply_smart_descriptions_to_button(btn, attr_key, lang=use_lang, fallback_label=display_name)

    try:
        btn.clicked.disconnect()
    except RuntimeError:
        pass

    btn.clicked.connect(
        lambda _checked=False, b=btn: bubble.show_for_widget(
            b,
            str(b.property("smart_title") or ""),
            str(b.property("smart_desc") or ""),
        )
    )

    val_lbl = QLabel(raw_value, parent)
    val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return name_lbl, btn, val_lbl


def refresh_smart_widgets_language(
    root: QWidget,
    bubble: SmartInfoBubble | None,
    lang: str,
) -> None:
    """Przelicza opisy dla przycisków '?' oraz odświeża otwartą chmurkę przy zmianie języka."""
    use_lang = normalize_lang(lang)

    for btn in root.findChildren(QPushButton):
        attr_key = btn.property("smart_key")
        if attr_key:
            fb = btn.property("smart_fallback_label") or None
            info = apply_smart_descriptions_to_button(
                btn,
                str(attr_key),
                lang=use_lang,
                fallback_label=str(fb) if fb else None,
            )
            _refresh_open_bubble_content(bubble, btn, info)


def refresh_smart_table_language(
    table: QTableWidget,
    col_name: int,
    col_info: int,
    bubble: SmartInfoBubble | None,
    lang: str,
) -> None:
    """Odświeża przyciski '?' w kolumnie Info dla QTableWidget przy zmianie języka."""
    use_lang = normalize_lang(lang)

    for row in range(table.rowCount()):
        item = table.item(row, col_name)
        attr_key = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        cell_widget = table.cellWidget(row, col_info)
        btn = cell_widget.findChild(QPushButton) if cell_widget is not None else None

        key_to_use = attr_key or (btn.property("smart_key") if btn is not None else None)
        if not key_to_use:
            continue

        fb = item.text() if item is not None else None
        if btn is not None:
            info = apply_smart_descriptions_to_button(
                btn,
                str(key_to_use),
                lang=use_lang,
                fallback_label=fb,
            )
            _refresh_open_bubble_content(bubble, btn, info)
