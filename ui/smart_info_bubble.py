from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class SmartInfoBubble(QFrame):
    """Pływająca chmurka z opisem parametru S.M.A.R.T. zamykana po kliknięciu poza nią."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            parent,
            Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMaximumWidth(420)
        self._anchor_widget: QWidget | None = None
        self._filter_installed = False

        self.setStyleSheet(
            """
            QFrame {
                background-color: #1f242d;
                color: #f3f6fa;
                border: 1px solid #4b5565;
                border-radius: 8px;
            }
            QLabel#smartBubbleTitle {
                font-weight: 600;
                font-size: 13px;
                color: #8ab4f8;
            }
            QLabel#smartBubbleBody {
                font-size: 12px;
                line-height: 1.35;
            }
            QPushButton#smartBubbleClose {
                border: none;
                background: transparent;
                color: #b8c2d1;
                font-weight: 700;
                padding: 0 4px;
            }
            QPushButton#smartBubbleClose:hover {
                color: #ffffff;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(8)

        self._title_lbl = QLabel("", self)
        self._title_lbl.setObjectName("smartBubbleTitle")
        self._title_lbl.setWordWrap(True)

        self._close_btn = QPushButton("×", self)
        self._close_btn.setObjectName("smartBubbleClose")
        self._close_btn.setFixedSize(20, 20)
        self._close_btn.clicked.connect(self.hide_bubble)

        top_row.addWidget(self._title_lbl, 1)
        top_row.addWidget(self._close_btn, 0)

        self._body_lbl = QLabel("", self)
        self._body_lbl.setObjectName("smartBubbleBody")
        self._body_lbl.setWordWrap(True)
        self._body_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        root.addLayout(top_row)
        root.addWidget(self._body_lbl)

    def _ensure_app_filter(self) -> None:
        if self._filter_installed:
            return
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            self._filter_installed = True

    def hide_bubble(self) -> None:
        self._anchor_widget = None
        self.hide()

    def _is_related_widget(self, obj: QObject | None) -> bool:
        if not isinstance(obj, QWidget):
            return False
        if obj is self or self.isAncestorOf(obj):
            return True
        if self._anchor_widget is not None and (
            obj is self._anchor_widget or self._anchor_widget.isAncestorOf(obj)
        ):
            return True
        return False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if self.isVisible():
            et = event.type()
            if et == QEvent.Type.KeyPress and getattr(event, "key", lambda: None)() == Qt.Key.Key_Escape:
                self.hide_bubble()
                return False

            if et in (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.NonClientAreaMouseButtonPress,
                QEvent.Type.FocusIn,
            ):
                if not self._is_related_widget(watched):
                    self.hide_bubble()

        return super().eventFilter(watched, event)

    def show_for_widget(self, anchor: QWidget, title: str, description: str, *, force_show: bool = False) -> None:
        self._ensure_app_filter()

        if not force_show and self.isVisible() and self._anchor_widget is anchor and self._title_lbl.text() == title:
            self.hide_bubble()
            return

        self._anchor_widget = anchor
        self._title_lbl.setText(title)
        self._body_lbl.setText(description)
        self.adjustSize()

        global_pos = anchor.mapToGlobal(QPoint(anchor.width() + 6, 0))
        screen = QGuiApplication.screenAt(global_pos) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = global_pos.x()
            y = global_pos.y()
            if x + self.width() > avail.right():
                x = max(avail.left() + 4, anchor.mapToGlobal(QPoint(0, 0)).x() - self.width() - 6)
            if y + self.height() > avail.bottom():
                y = max(avail.top() + 4, avail.bottom() - self.height() - 4)
            if y < avail.top():
                y = avail.top() + 4
            global_pos = QPoint(x, y)

        self.move(global_pos)
        if not self.isVisible() or force_show:
            self.show()
        self.raise_()


def make_smart_info_button(
    param_title: str,
    description: str,
    bubble: SmartInfoBubble,
    parent: QWidget | None = None,
) -> QPushButton:
    """Tworzy kompaktowy przycisk '?' obok parametru S.M.A.R.T. z tooltipem i chmurką."""
    btn = QPushButton("?", parent)
    btn.setFixedSize(20, 20)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setStyleSheet(
        """
        QPushButton {
            border: 1px solid #5c6675;
            border-radius: 10px;
            font-size: 11px;
            font-weight: 700;
            padding: 0;
        }
        QPushButton:hover {
            border-color: #8ab4f8;
        }
        """
    )
    btn.clicked.connect(lambda _checked=False: bubble.show_for_widget(btn, param_title, description))
    return btn
