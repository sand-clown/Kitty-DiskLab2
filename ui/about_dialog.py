from __future__ import annotations

from pathlib import Path
from PySide6.QtCore import Qt

from version import APP_VERSION
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

PROJECT_EMAIL = "sand-clown@niebieskiekran.pl"
PROJECT_GITHUB_USER = "sand-clown"
PROJECT_GITHUB_URL = "https://github.com/sand-clown"
PROJECT_REPO_URL = "https://github.com/sand-clown/Kitty-DiskLab2"
RELATED_REPO_URL = "https://github.com/sand-clown/kicia-graf-local"


def logo_path() -> Path:
    return Path(__file__).resolve().parent.parent / "assets" / "logo.svg"


def load_app_icon() -> QIcon:
    p = logo_path()
    return QIcon(str(p)) if p.exists() else QIcon()


class AboutDialog(QDialog):
    def __init__(self, lang: str = "pl", parent=None) -> None:
        super().__init__(parent)
        self.lang = (lang or "pl").lower()
        is_pl = self.lang == "pl"

        self.setWindowTitle(
            f"O programie — Kitty-DiskLab2 v{APP_VERSION}" if is_pl else f"About — Kitty-DiskLab2 v{APP_VERSION}"
        )
        self.setMinimumWidth(470)
        icon = load_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        top_row = QHBoxLayout()
        top_row.setSpacing(14)

        icon_lbl = QLabel()
        if not icon.isNull():
            icon_lbl.setPixmap(icon.pixmap(76, 76))
        icon_lbl.setFixedSize(80, 80)
        top_row.addWidget(icon_lbl, alignment=Qt.AlignmentFlag.AlignTop)

        title_box = QVBoxLayout()
        title_box.setSpacing(4)
        lbl_title = QLabel(
            f"<b>Kitty-DiskLab2</b> <span style='color:#64748b;'>v{APP_VERSION}</span>"
        )
        lbl_title.setTextFormat(Qt.TextFormat.RichText)
        lbl_title.setStyleSheet("font-size: 16px;")

        lbl_desc = QLabel(
            "Kitty-DiskLab2 — bo każdy podejrzany sektor trzeba najpierw porządnie obwąchać łapką. "
            "Skaner powierzchni (NVMe, SSD SATA, mSATA, HDD, USB) z wykresem 0%–100%, "
            "S.M.A.R.T. oraz siatką sektorów na żywo."
            if is_pl
            else "Kitty-DiskLab2 — because every suspicious sector deserves a proper paw inspection. "
            "Surface scanner (NVMe, SATA SSD, mSATA, HDD, USB) with a 0%–100% live chart, "
            "S.M.A.R.T., and sector grid."
        )
        lbl_desc.setWordWrap(True)

        title_box.addWidget(lbl_title)
        title_box.addWidget(lbl_desc)
        top_row.addLayout(title_box, stretch=1)
        layout.addLayout(top_row)

        info_text = (
            f"<b>Licencja:</b> GNU General Public License v3.0 (GPLv3)<br>"
            f"<b>GitHub:</b> <a href='{PROJECT_GITHUB_URL}'>{PROJECT_GITHUB_USER}</a> "
            f"(<a href='{PROJECT_REPO_URL}'>kitty-disklab2</a>)<br>"
            f"<b>Powiązany projekt:</b> <a href='{RELATED_REPO_URL}'>kicia-graf-local</a><br>"
            f"<b>E-mail:</b> <a href='mailto:{PROJECT_EMAIL}'>{PROJECT_EMAIL}</a>"
            if is_pl
            else f"<b>License:</b> GNU General Public License v3.0 (GPLv3)<br>"
            f"<b>GitHub:</b> <a href='{PROJECT_GITHUB_URL}'>{PROJECT_GITHUB_USER}</a> "
            f"(<a href='{PROJECT_REPO_URL}'>kitty-disklab2</a>)<br>"
            f"<b>Related Project:</b> <a href='{RELATED_REPO_URL}'>kicia-graf-local</a><br>"
            f"<b>Email:</b> <a href='mailto:{PROJECT_EMAIL}'>{PROJECT_EMAIL}</a>"
        )
        lbl_info = QLabel(info_text)
        lbl_info.setTextFormat(Qt.TextFormat.RichText)
        lbl_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        lbl_info.setOpenExternalLinks(True)
        lbl_info.setWordWrap(True)
        notes_text = (
            "<b>Co nowego w v1.1.2:</b> skok po błędach odczytu/UNC do kolejnej granicy 1 MiB, "
            "prędkość i ETA liczone po faktycznie odczytanych bajtach, wznowienie skanu po UNC "
            "oraz optymalizacja siatki sektorów i podsumowania."
            if is_pl
            else "<b>What's new in v1.1.2:</b> 1 MiB skip after read/UNC errors, "
            "speed and ETA calculated from measured bytes, resume after UNC skip, "
            "and faster sector grid and summary dialog."
        )
        lbl_notes = QLabel(notes_text)
        lbl_notes.setTextFormat(Qt.TextFormat.RichText)
        lbl_notes.setWordWrap(True)
        layout.addWidget(lbl_notes)
        layout.addWidget(lbl_info)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_close = QPushButton("Zamknij" if is_pl else "Close")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)
