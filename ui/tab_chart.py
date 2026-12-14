from typing import Any

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from data_layer.models import ScanSample
from data_layer.store import BUCKET_KEYS
from i18n import Translator

LEGEND_SPECS: list[tuple[str, str]] = [
    ("<=5ms", "#4ade80"),
    ("<=20ms", "#38bdf8"),
    ("<=50ms", "#facc15"),
    ("<=150ms", "#fb923c"),
    (">150ms", "#c084fc"),
    ("UNC", "#f87171"),
]


def _chart_thresholds(
    block_size: int = 65536,
    slow_threshold_ms: float = 0.0,
) -> tuple[float, float, float, float]:
    bs = max(4096, int(block_size or 65536))
    size_scale = max(1.0, (bs / 65536.0) ** 0.55)
    t1 = 5.0 * size_scale
    t2 = 20.0 * size_scale
    t3 = 50.0 * size_scale
    t4 = 150.0 * size_scale

    if slow_threshold_ms and slow_threshold_ms > 0:
        cal_ratio = max(0.5, min(4.0, float(slow_threshold_ms) / max(1.0, t3)))
        t1 *= cal_ratio
        t2 *= cal_ratio
        t3 *= cal_ratio
        t4 *= cal_ratio

    return (round(t1, 1), round(t2, 1), round(t3, 1), round(t4, 1))


class LatencyPlotCanvas(QWidget):
    """Wykres 0%–100%: cienka linia mediany prędkości (MB/s) i rozproszone punkty opóźnienia (ms)."""

    NUM_BINS: int = 500

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.samples: list[ScanSample] = []
        self.total_samples_hint: int = 0
        self.thresholds: tuple[float, float, float, float] = (5.0, 20.0, 50.0, 150.0)
        self.setMinimumHeight(300)

    def set_samples(self, samples: list[ScanSample], total_hint: int = 0) -> None:
        self.samples = list(samples)
        self.total_samples_hint = max(len(samples), int(total_hint or 0))
        self.update()

    @staticmethod
    def _percentile(sorted_vals: list[float], pct: float) -> float:
        if not sorted_vals:
            return 0.0
        if len(sorted_vals) == 1:
            return float(sorted_vals[0])
        pos = (len(sorted_vals) - 1) * (pct / 100.0)
        lo = int(pos)
        hi = min(len(sorted_vals) - 1, lo + 1)
        frac = pos - lo
        return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)

    def _color_for_latency(self, lat: float, is_unc: bool = False) -> QColor:
        if is_unc:
            return QColor("#ef4444")
        t1, t2, t3, t4 = self.thresholds
        if lat <= t1:
            return QColor("#4ade80")
        if lat <= t2:
            return QColor("#38bdf8")
        if lat <= t3:
            return QColor("#facc15")
        if lat <= t4:
            return QColor("#fb923c")
        return QColor("#c084fc")

    def paintEvent(self, _event: Any) -> None:
        from PySide6.QtCore import QPointF

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(64, 22, -56, -34)
        if rect.width() <= 40 or rect.height() <= 40:
            return

        painter.fillRect(self.rect(), QColor("#11151d"))
        painter.fillRect(rect, QColor("#161b26"))

        raw_speeds = [max(0.0, float(getattr(s, "throughput_mbs", 0.0) or 0.0)) for s in self.samples]
        raw_lats = [max(0.0, float(getattr(s, "latency_ms", 0.0) or 0.0)) for s in self.samples]
        raw_unc = [str(getattr(s, "status", "OK") or "OK").upper() == "UNC" for s in self.samples]

        valid_speeds = [v for v in raw_speeds if v > 0.1]
        total_span = max(self.total_samples_hint, len(self.samples), 1)
        num_bins = min(self.NUM_BINS, max(80, int(rect.width())))

        buckets_spd: list[list[float]] = [[] for _ in range(num_bins)]
        buckets_lat: list[list[float]] = [[] for _ in range(num_bins)]
        buckets_unc: list[int] = [0 for _ in range(num_bins)]

        sample_coords: list[tuple[float, float, float, bool]] = []
        for i, s in enumerate(self.samples):
            s_idx = int(getattr(s, "index", i) or i)
            ratio = max(0.0, min(1.0, s_idx / max(1, total_span - 1))) if total_span > 1 else 0.0
            x_px = rect.left() + ratio * rect.width()
            b_idx = min(num_bins - 1, max(0, int(ratio * (num_bins - 1))))
            spd_v = raw_speeds[i]
            lat_v = raw_lats[i]
            unc_v = raw_unc[i]

            if spd_v > 0.1:
                buckets_spd[b_idx].append(spd_v)
            buckets_lat[b_idx].append(lat_v)
            if unc_v:
                buckets_unc[b_idx] += 1
            sample_coords.append((x_px, spd_v, lat_v, unc_v))

        bin_stats: list[dict[str, Any] | None] = []
        for b in range(num_bins):
            if not buckets_spd[b] and not buckets_lat[b]:
                bin_stats.append(None)
                continue
            s_sorted = sorted(buckets_spd[b])
            l_sorted = sorted(buckets_lat[b])
            x_center = rect.left() + ((b + 0.5) / num_bins) * rect.width()
            bin_stats.append(
                {
                    "b": b,
                    "x": x_center,
                    "med_spd": self._percentile(s_sorted, 50.0) if s_sorted else None,
                    "med_lat": self._percentile(l_sorted, 50.0) if l_sorted else 0.0,
                    "max_lat": max(l_sorted) if l_sorted else 0.0,
                    "unc_count": buckets_unc[b],
                    "anomaly": None,
                }
            )

        spd_bins = [(pos, b_idx) for pos, b_idx in enumerate(
            [idx for idx, st in enumerate(bin_stats) if st is not None and st["med_spd"] is not None]
        )]
        spd_indices = [idx for idx, st in enumerate(bin_stats) if st is not None and st["med_spd"] is not None]

        for pos, b_idx in enumerate(spd_indices):
            st = bin_stats[b_idx]
            assert st is not None
            if st["unc_count"] > 0:
                st["anomaly"] = "unc"
                continue

            neigh_spds: list[float] = []
            for d in range(-7, 8):
                if d == 0:
                    continue
                n_pos = pos + d
                if 0 <= n_pos < len(spd_indices):
                    n_st = bin_stats[spd_indices[n_pos]]
                    if n_st is not None and n_st["med_spd"] is not None:
                        neigh_spds.append(n_st["med_spd"])

            local_ref = self._percentile(sorted(neigh_spds), 50.0) if neigh_spds else st["med_spd"]
            if local_ref > 1.0 and st["med_spd"] < local_ref * 0.72:
                st["anomaly"] = "local_drop"
            elif st["max_lat"] > max(self.thresholds[3] * 1.1, st["med_lat"] * 3.0):
                st["anomaly"] = "access_issue"

        streak = 0
        streak_start = 0
        for pos, b_idx in enumerate(spd_indices):
            st = bin_stats[b_idx]
            assert st is not None
            if st["anomaly"] == "local_drop":
                if streak == 0:
                    streak_start = pos
                streak += 1
            else:
                if streak >= 3:
                    for k in range(streak_start, pos):
                        k_st = bin_stats[spd_indices[k]]
                        if k_st is not None:
                            k_st["anomaly"] = "suspect_run"
                streak = 0
        if streak >= 3:
            for k in range(streak_start, len(spd_indices)):
                k_st = bin_stats[spd_indices[k]]
                if k_st is not None:
                    k_st["anomaly"] = "suspect_run"

        max_speed = max([100.0] + valid_speeds)
        max_speed = max(50.0, ((int(max_speed) // 50) + 1) * 50.0)

        lat_p95 = self._percentile(sorted(raw_lats), 95.0) if raw_lats else self.thresholds[2]
        max_lat = max([40.0, lat_p95 * 1.25])
        max_lat = max(20.0, ((int(max_lat) // 20) + 1) * 20.0)

        grid_pen = QPen(QColor("#262f40"), 1.0, Qt.PenStyle.SolidLine)
        label_pen = QPen(QColor("#a3b0c4"), 1.0)
        font = painter.font()
        font.setPointSize(8)
        painter.setFont(font)

        # Nagłówki jednostek nad osiami jak na wzorze
        painter.setPen(QColor("#38bdf8"))
        painter.drawText(6, 14, "MB/s")
        painter.setPen(QColor("#facc15"))
        painter.drawText(rect.right() + 8, 14, "ms")

        rows = 5
        for r in range(rows + 1):
            frac = r / rows
            y = rect.top() + int(round(frac * rect.height()))
            painter.setPen(grid_pen)
            painter.drawLine(rect.left(), y, rect.right(), y)

            spd_val = max_speed * (1.0 - frac)
            lat_val = max_lat * (1.0 - frac)
            painter.setPen(QColor("#7dd3fc"))
            painter.drawText(4, y + 4, f"{spd_val:.0f}")
            painter.setPen(QColor("#fde047"))
            painter.drawText(rect.right() + 8, y + 4, f"{lat_val:.0f}")

        for pct in range(0, 101, 10):
            x = rect.left() + int(round((pct / 100.0) * rect.width()))
            painter.setPen(grid_pen)
            painter.drawLine(x, rect.top(), x, rect.bottom())
            painter.setPen(label_pen)
            painter.drawText(x - 12, rect.bottom() + 16, f"{pct}%")

        painter.setPen(QPen(QColor("#3d495e"), 1.0))
        painter.drawRect(rect)

        if not self.samples:
            painter.setPen(QColor("#8b97ab"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "0% – 100%")
            return

        # Zagregowana seria opóźnień po kubełkach (maks. num_bins punktów zamiast tysięcy próbek)
        lat_pts: list[tuple[QPointF, float, bool]] = []
        for st in bin_stats:
            if st is None:
                continue
            med_l = float(st.get("med_lat") or 0.0)
            unc_c = int(st.get("unc_count") or 0)
            if med_l <= 0.0 and unc_c <= 0:
                continue
            y_lat = rect.bottom() - min(1.0, med_l / max_lat) * rect.height()
            lat_pts.append((QPointF(st["x"], y_lat), med_l, unc_c > 0))

        if len(lat_pts) >= 2:
            for i in range(1, len(lat_pts)):
                p1, l1, u1 = lat_pts[i - 1]
                p2, l2, u2 = lat_pts[i]
                col = self._color_for_latency(max(l1, l2), u1 or u2)
                col.setAlpha(140)
                painter.setPen(QPen(col, 1.2))
                painter.drawLine(p1, p2)

        painter.setPen(Qt.PenStyle.NoPen)
        for pt, med_l, is_unc in lat_pts:
            if not is_unc and med_l < self.thresholds[2]:
                continue
            c = self._color_for_latency(med_l, is_unc)
            c.setAlpha(220 if is_unc else 175)
            painter.setBrush(c)
            painter.drawEllipse(pt, 2.8 if is_unc else 1.8, 2.8 if is_unc else 1.8)

        # Jedna główna linia prędkości po medianach kubełków
        curve_pts: list[tuple[QPointF, dict[str, Any]]] = []
        for b_idx in spd_indices:
            st = bin_stats[b_idx]
            if st is None or st["med_spd"] is None:
                continue
            y_spd = rect.bottom() - min(1.0, st["med_spd"] / max_speed) * rect.height()
            curve_pts.append((QPointF(st["x"], y_spd), st))

        if len(curve_pts) >= 2:
            spd_pen = QPen(QColor("#38bdf8"), 1.8)
            painter.setPen(spd_pen)
            for i in range(1, len(curve_pts)):
                painter.drawLine(curve_pts[i - 1][0], curve_pts[i][0])

        # Wyraźne markery wyłącznie dla nietypowych zdarzeń i tendencji
        for pt, st in curve_pts:
            anom = st["anomaly"]
            if not anom:
                continue
            if anom == "unc":
                col = QColor("#ef4444")
                radius = 4.2
            elif anom == "suspect_run":
                col = QColor("#f97316")
                radius = 3.8
            elif anom == "access_issue":
                col = QColor("#c084fc")
                radius = 3.6
            else:
                col = QColor("#eab308")
                radius = 3.4
            painter.setPen(QPen(QColor("#0f172a"), 1.1))
            painter.setBrush(col)
            painter.drawEllipse(pt, radius, radius)


class ChartTab(QWidget):
    def __init__(self, tr: Translator, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tr = tr

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(8)

        self.lbl_header = QLabel()
        self.lbl_header.setObjectName("TitleLabel")
        header_row.addWidget(self.lbl_header)

        self.btn_chart_help = QToolButton()
        self.btn_chart_help.setText("?")
        self.btn_chart_help.setFixedSize(22, 22)
        self.btn_chart_help.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_chart_help.clicked.connect(self._show_chart_help)
        header_row.addWidget(self.btn_chart_help)
        header_row.addStretch()

        self.lbl_sub = QLabel()
        self.lbl_sub.setObjectName("MutedLabel")
        layout.addLayout(header_row)
        layout.addWidget(self.lbl_sub)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(16)
        self.lbl_count = QLabel()
        self.lbl_avg = QLabel()
        self.lbl_max = QLabel()
        self.lbl_speed_min = QLabel()
        self.lbl_speed_max = QLabel()
        self.lbl_speed_avg = QLabel()
        self.lbl_block = QLabel()
        self.lbl_profile = QLabel()
        for lbl in (
            self.lbl_count,
            self.lbl_avg,
            self.lbl_max,
            self.lbl_speed_min,
            self.lbl_speed_max,
            self.lbl_speed_avg,
            self.lbl_block,
            self.lbl_profile,
        ):
            stats_row.addWidget(lbl)
        stats_row.addStretch()

        layout.addLayout(stats_row)

        self.canvas = LatencyPlotCanvas()
        layout.addWidget(self.canvas, stretch=1)

        buckets_frame = QFrame()
        buckets_frame.setObjectName("PanelCard")
        buckets_layout = QHBoxLayout(buckets_frame)
        buckets_layout.setContentsMargins(10, 6, 10, 6)
        buckets_layout.setSpacing(12)
        self.bucket_labels: dict[str, QLabel] = {}
        keys = list(dict.fromkeys([*(k for k, _ in LEGEND_SPECS), *BUCKET_KEYS]))
        color_map = dict(LEGEND_SPECS)
        for key in keys:
            color_hex = color_map.get(key, "#94a3b8")
            item_wrap = QHBoxLayout()
            item_wrap.setSpacing(5)
            swatch = QLabel()
            swatch.setFixedSize(12, 12)
            swatch.setStyleSheet(
                f"background-color: {color_hex}; border-radius: 2px; border: 1px solid #263042;"
            )
            lbl = QLabel(f"<b>{key}</b>: 0")
            self.bucket_labels[key] = lbl
            item_wrap.addWidget(swatch)
            item_wrap.addWidget(lbl)
            buckets_layout.addLayout(item_wrap)
        buckets_layout.addStretch()
        layout.addWidget(buckets_frame)

    def _show_chart_help(self) -> None:
        if self.tr.lang == "pl":
            title = "Legenda i opis wykresu (0% – 100%)"
            body = (
                "<b>Legenda wykresu:</b><br>"
                "• <b>Niebieska linia (lewa oś — MB/s)</b>: mediana prędkości odczytu w przedziałach powierzchni "
                "(z pominięciem zerowych odczytów, aby chwilowe zera nie tworzyły ostrych „igieł”).<br>"
                "• <b>Kolorowe kropki (prawa oś — ms)</b>: czasy dostępu pojedynczych próbek według progów "
                "zależnych od rozmiaru bloku i kalibracji.<br>"
                "• <b>Dolny pasek progów</b>: odpowiada licznikom przedziałów czasu dostępu oraz błędów <b>UNC</b>.<br><br>"
                "<b>Jak interpretować przebieg:</b><br>"
                "• <b>Oś pozioma (0% – 100%)</b>: położenie na pojemności nośnika od początku do końca skanu.<br>"
                "• <b>Zielone kropki</b>: najszybsze czasy dostępu; <b>niebieskie</b>: prawidłowe dłuższe dostępy; "
                "<b>żółte / pomarańczowe / fioletowe</b>: rosnące opóźnienia lub lokalne anomalie; <b>czerwone (UNC)</b>: błąd odczytu.<br>"
                "• <b>Analiza lokalna</b>: porównuje przedział do sąsiednich odcinków, więc naturalny spadek prędkości HDD "
                "w stronę wewnętrznych ścieżek nie jest traktowany jako usterka."
            )
        else:
            title = "Chart Legend & Guide (0% – 100%)"
            body = (
                "<b>Chart legend:</b><br>"
                "• <b>Blue line (left axis — MB/s)</b>: median read throughput across capacity bins "
                "(ignoring zero readings so brief zeros do not create sharp spikes).<br>"
                "• <b>Colored dots (right axis — ms)</b>: access latency of individual samples using thresholds "
                "scaled to block size and calibration.<br>"
                "• <b>Bottom threshold bar</b>: matches latency bucket counters and <b>UNC</b> read errors.<br><br>"
                "<b>How to read the chart:</b><br>"
                "• <b>Horizontal axis (0% – 100%)</b>: position across drive capacity from start to end of scan.<br>"
                "• <b>Green dots</b>: fastest access times; <b>blue</b>: normal longer latencies; "
                "<b>yellow / orange / purple</b>: elevated latency or local anomalies; <b>red (UNC)</b>: read error.<br>"
                "• <b>Local comparison</b>: evaluates bins against nearby segments rather than the whole-drive average, "
                "avoiding false alarms from natural HDD throughput drop toward inner tracks."
            )
        QMessageBox.information(self, title, body)


    def render(self, snap: dict[str, Any]) -> None:
        self.lbl_header.setText(self.tr.t("chart_header"))
        if hasattr(self, "btn_chart_help"):
            self.btn_chart_help.setToolTip("Jak czytać wykres" if self.tr.lang == "pl" else "How to read the chart")
        self.lbl_sub.setText(self.tr.t("chart_sub"))

        samples: list[ScanSample] = snap.get("samples", [])
        self.canvas.set_samples(samples, total_hint=int(snap.get('total_blocks') or snap.get('estimated_blocks') or 0))

        count = len(samples)
        avg = sum(s.latency_ms for s in samples) / count if count else 0.0
        max_val = max((s.latency_ms for s in samples), default=0.0)

        speeds = [float(s.throughput_mbs) for s in samples if s.throughput_mbs >= 0]
        min_pool = speeds[1:] if len(speeds) > 1 else speeds
        if min_pool:
            s_min = min(min_pool)
            s_max = max(speeds)
            s_avg = sum(speeds) / len(speeds)
        else:
            s_min = s_max = s_avg = 0.0

        self.lbl_count.setText(self.tr.t("chart_samples_count", count=count))
        self.lbl_avg.setText(self.tr.t("chart_avg_lat", avg=avg))
        self.lbl_max.setText(self.tr.t("chart_max_lat", max_val=max_val))

        blk_bytes = int(snap.get("block_size") or 0)
        blk_txt = f"{blk_bytes // 1024} KiB" if 0 < blk_bytes < 1024 * 1024 else (f"{blk_bytes // (1024 * 1024)} MiB" if blk_bytes >= 1024 * 1024 else "-")
        if self.tr.lang == "pl":
            self.lbl_speed_min.setText(f"<b>Min:</b> {s_min:.1f} MB/s")
            self.lbl_speed_max.setText(f"<b>Max:</b> {s_max:.1f} MB/s")
            self.lbl_speed_avg.setText(f"<b>Śr.:</b> {s_avg:.1f} MB/s")
            prof_txt = str(snap.get("profile_label") or "-")
            thr_val = float(snap.get("slow_threshold_ms") or 0.0)
            self.lbl_block.setText(f"<b>Blok:</b> {blk_txt}")
            self.lbl_profile.setText(f"<b>Profil:</b> {prof_txt} ({thr_val:.1f} ms)")
        else:
            self.lbl_speed_min.setText(f"<b>Min:</b> {s_min:.1f} MB/s")
            self.lbl_speed_max.setText(f"<b>Max:</b> {s_max:.1f} MB/s")
            self.lbl_speed_avg.setText(f"<b>Avg:</b> {s_avg:.1f} MB/s")
            prof_txt = str(snap.get("profile_label") or "-")
            thr_val = float(snap.get("slow_threshold_ms") or 0.0)
            self.lbl_block.setText(f"<b>Block:</b> {blk_txt}")
            self.lbl_profile.setText(f"<b>Profile:</b> {prof_txt} ({thr_val:.1f} ms)")

        thresholds = _chart_thresholds(
            block_size=blk_bytes or 65536,
            slow_threshold_ms=float(snap.get("slow_threshold_ms") or 0.0),
        )
        self.canvas.thresholds = thresholds
        t1, t2, t3, t4 = thresholds
        dyn_keys = [
            f"<={t1:g}ms",
            f"<={t2:g}ms",
            f"<={t3:g}ms",
            f"<={t4:g}ms",
            f">{t4:g}ms",
            "UNC",
        ]
        counts = [0] * 6
        for s in samples:
            if s.status == "UNC":
                counts[5] += 1
            elif s.latency_ms <= t1:
                counts[0] += 1
            elif s.latency_ms <= t2:
                counts[1] += 1
            elif s.latency_ms <= t3:
                counts[2] += 1
            elif s.latency_ms <= t4:
                counts[3] += 1
            else:
                counts[4] += 1

        for idx, ((base_key, _color_hex), dyn_key, cnt) in enumerate(zip(LEGEND_SPECS, dyn_keys, counts)):
            lbl = self.bucket_labels.get(base_key)
            if lbl is not None:
                lbl.setText(f"<b>{dyn_key}</b>: {cnt}")
            elif idx < len(self.bucket_labels):
                ordered_lbl = list(self.bucket_labels.values())[idx]
                ordered_lbl.setText(f"<b>{dyn_key}</b>: {cnt}")
