import os
import time
from typing import Any

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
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


def compute_uniformity_pct(speeds: list[float]) -> float:
    """Zwraca orientacyjną równomierność prędkości (0%–100%) względem średniej."""
    clean = [float(v) for v in speeds if v > 0.0]
    if len(clean) < 2:
        return 100.0 if clean else 0.0
    avg = sum(clean) / len(clean)
    if avg <= 0.0:
        return 0.0
    mad = sum(abs(v - avg) for v in clean) / len(clean)
    uniformity = max(0.0, min(100.0, (1.0 - (mad / avg)) * 100.0))
    return round(uniformity, 1)


def compute_surface_speed_profile(speeds: list[float]) -> dict[str, Any]:
    """Analizuje udział % powierzchni w strefach prędkości oraz odchylenie od szczytu."""
    clean = [float(v) for v in speeds if v > 0.05]
    if not clean:
        return {
            "peak_ref": 0.0,
            "high_pct": 0.0,
            "high_avg": 0.0,
            "mid_pct": 0.0,
            "mid_avg": 0.0,
            "low_pct": 0.0,
            "low_avg": 0.0,
            "degraded_over_20pct": False,
        }

    # Jako punkt odniesienia szczytu bierzemy 95. percentyl (lub max), aby pojedynczy skok nie zaniżał reszty
    ordered = sorted(clean)
    idx_p95 = min(len(ordered) - 1, int(0.95 * (len(ordered) - 1)))
    peak_ref = max(ordered[idx_p95], ordered[-1] * 0.85) if len(ordered) > 1 else ordered[-1]
    peak_ref = max(1.0, peak_ref)

    high_lo = peak_ref * 0.80
    low_hi = peak_ref * 0.50

    high_vals = [v for v in clean if v >= high_lo]
    low_vals = [v for v in clean if v < low_hi]
    mid_vals = [v for v in clean if low_hi <= v < high_lo]

    total = float(len(clean))
    high_pct = round((len(high_vals) / total) * 100.0, 1)
    mid_pct = round((len(mid_vals) / total) * 100.0, 1)
    low_pct = round((len(low_vals) / total) * 100.0, 1)

    high_avg = (sum(high_vals) / len(high_vals)) if high_vals else 0.0
    mid_avg = (sum(mid_vals) / len(mid_vals)) if mid_vals else 0.0
    low_avg = (sum(low_vals) / len(low_vals)) if low_vals else 0.0

    return {
        "peak_ref": peak_ref,
        "high_pct": high_pct,
        "high_avg": high_avg,
        "mid_pct": mid_pct,
        "mid_avg": mid_avg,
        "low_pct": low_pct,
        "low_avg": low_avg,
        "degraded_over_20pct": low_pct > 20.0,
    }


def compute_extreme_band_averages(speeds: list[float]) -> tuple[float, float]:
    """Zwraca (średnia_z_najniższych, średnia_z_najwyższych) dla dolnego i górnego kwartyla."""
    clean = sorted(float(v) for v in speeds if v > 0.0)
    if not clean:
        return (0.0, 0.0)
    if len(clean) == 1:
        return (clean[0], clean[0])
    q_count = max(1, len(clean) // 4)
    low_avg = sum(clean[:q_count]) / q_count
    high_avg = sum(clean[-q_count:]) / q_count
    return (low_avg, high_avg)


def _compute_local_trends(
    values: list[tuple[float, float]],
) -> tuple[list[tuple[float, float]], list[tuple[float, float]], list[tuple[float, float]]]:
    """Lokalne trendy P10/P50/P90; puste koszyki rozdzielają odcinki."""
    import math

    if not values:
        return [], [], []

    ordered = sorted(
        (max(0.0, min(1.0, float(x))), max(0.0, float(speed)))
        for x, speed in values
    )
    bin_count = min(40, max(8, int(len(ordered) ** 0.5 * 2)))
    bins = [[] for _ in range(bin_count)]

    for x, speed in ordered:
        index = min(bin_count - 1, int(x * bin_count))
        bins[index].append((x, speed))

    def percentile(items, pct):
        data = sorted(items)
        if len(data) == 1:
            return data[0]
        position = (len(data) - 1) * pct
        lower = int(position)
        upper = min(len(data) - 1, lower + 1)
        fraction = position - lower
        return data[lower] * (1.0 - fraction) + data[upper] * fraction

    lower = []
    middle = []
    upper = []
    run = []

    def flush_run():
        if not run:
            return

        for index, item in enumerate(run):
            window = (
                run[max(0, index - 1):min(len(run), index + 2)]
                if len(run) >= 5 else [item]
            )
            lower.append((item[0], sum(row[1] for row in window) / len(window)))
            middle.append((item[0], sum(row[2] for row in window) / len(window)))
            upper.append((item[0], sum(row[3] for row in window) / len(window)))

        lower.append((float("nan"), float("nan")))
        middle.append((float("nan"), float("nan")))
        upper.append((float("nan"), float("nan")))
        run.clear()

    for bucket in bins:
        if not bucket:
            flush_run()
            continue

        speeds = [speed for _, speed in bucket]
        center = sum(x for x, _ in bucket) / len(bucket)
        run.append((
            center,
            percentile(speeds, 0.10),
            percentile(speeds, 0.50),
            percentile(speeds, 0.90),
        ))

    flush_run()

    for line in (lower, middle, upper):
        if line and math.isnan(line[-1][0]):
            line.pop()

    return lower, middle, upper



def _aggregate_chart_columns(
    values: list[tuple[float, float, bool]],
    width: int,
) -> list[tuple[float, float, float, float, float, float, float, int]]:
    """Agreguje próbki do kolumn pikselowych.

    Wynik: (x, min, p10, median, mean, p90, max, unc_count).
    """
    import math

    width = max(1, int(width))
    buckets: list[list[float]] = [[] for _ in range(width)]
    unc_counts = [0] * width
    x_sums = [0.0] * width
    x_counts = [0] * width

    for x, speed, is_unc in values:
        try:
            x = float(x)
            speed = float(speed)
        except (TypeError, ValueError):
            continue

        if not math.isfinite(x) or not math.isfinite(speed):
            continue

        speed = max(0.0, speed)
        if not 0.0 <= x <= 1.0:
            continue

        index = min(width - 1, int(x * width))
        x_sums[index] += x
        x_counts[index] += 1

        if is_unc:
            unc_counts[index] += 1
        else:
            buckets[index].append(speed)

    result = []

    def percentile(data: list[float], pct: float) -> float:
        if len(data) == 1:
            return data[0]
        position = (len(data) - 1) * pct
        lower = int(position)
        upper = min(len(data) - 1, lower + 1)
        fraction = position - lower
        return data[lower] * (1.0 - fraction) + data[upper] * fraction

    for index, speeds in enumerate(buckets):
        if not speeds and not unc_counts[index]:
            continue

        if speeds:
            ordered = sorted(speeds)
            minimum = ordered[0]
            maximum = ordered[-1]
            p10 = percentile(ordered, 0.10)
            median = percentile(ordered, 0.50)
            mean = sum(ordered) / len(ordered)
            p90 = percentile(ordered, 0.90)
        else:
            minimum = maximum = p10 = median = mean = p90 = 0.0

        center = (
            x_sums[index] / x_counts[index]
            if x_counts[index]
            else (index + 0.5) / width
        )

        result.append((
            center, minimum, p10, median, mean, p90, maximum,
            unc_counts[index],
        ))

    return result


class ThroughputSurfaceCanvas(QWidget):
    """Prosty wykres prędkości odczytu względem rzeczywistego położenia LBA."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.visual_buckets: tuple[tuple, ...] = ()
        self.progress_pct = 0.0
        self.device_size_gb = 0.0
        self.device_size_bytes = 0
        self.random_mode = False
        self.lang = "pl"
        self.setMinimumHeight(310)

    def set_samples(
        self,
        samples: list[ScanSample],
        progress_pct: float = 0.0,
        device_size_gb: float = 0.0,
        lang: str = "pl",
        device_size_bytes: int = 0,
        random_mode: bool = False,
        visual_buckets: tuple[tuple, ...] = (),
    ) -> None:
        self.visual_buckets = visual_buckets
        try:
            self.progress_pct = max(0.0, min(100.0, float(progress_pct)))
        except (TypeError, ValueError):
            self.progress_pct = 0.0
        self.device_size_gb = max(0.0, float(device_size_gb or 0.0))
        self.device_size_bytes = max(0, int(device_size_bytes or 0))
        if not self.device_size_bytes and self.device_size_gb > 0:
            self.device_size_bytes = int(self.device_size_gb * 1_000_000_000)
        self.random_mode = bool(random_mode)
        self.lang = "en" if lang == "en" else "pl"
        self.update()

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#11151d"))

        rect = self.rect().adjusted(66, 26, -24, -44)
        if rect.width() <= 50 or rect.height() <= 50:
            return

        painter.fillRect(rect, QColor("#161b26"))

        font = painter.font()
        font.setPointSize(8)
        painter.setFont(font)

        painter.setPen(QColor("#38bdf8"))
        painter.drawText(8, 16, "MB/s")

        surface_label = (
            f"Powierzchnia ({self.device_size_gb:.1f} GB)"
            if self.lang == "pl" and self.device_size_gb > 0
            else (
                f"Surface ({self.device_size_gb:.1f} GB)"
                if self.device_size_gb > 0
                else ("Powierzchnia (0% – 100%)" if self.lang == "pl" else "Surface (0% – 100%)")
            )
        )
        painter.setPen(QColor("#94a3b8"))
        painter.drawText(rect.right() - 210, 16, surface_label)

        grid_pen = QPen(QColor("#262f40"), 1.0)
        label_pen = QPen(QColor("#a3b0c4"), 1.0)

        columns = []
        source = self.visual_buckets
        source_count = len(source)
        pixel_width = max(1, rect.width())

        if source_count:
            # Stała agregacja przestrzenna 4096 kubełków jest
            # przeliczana na aktualną szerokość canvasu.
            sums = [0.0] * pixel_width
            counts = [0] * pixel_width
            minima = [None] * pixel_width
            maxima = [0.0] * pixel_width
            unc_counts = [0] * pixel_width
            slow_counts = [0] * pixel_width

            for index, bucket in enumerate(source):
                pixel = min(
                    pixel_width - 1,
                    (index * pixel_width) // source_count,
                )
                speed_sum, speed_count, speed_min, speed_max, _ok, slow, unc = bucket

                sums[pixel] += float(speed_sum)
                counts[pixel] += int(speed_count)
                unc_counts[pixel] += int(unc)
                slow_counts[pixel] += int(slow)

                if speed_count:
                    if speed_min is not None:
                        current = minima[pixel]
                        minima[pixel] = (
                            float(speed_min)
                            if current is None
                            else min(current, float(speed_min))
                        )
                    maxima[pixel] = max(maxima[pixel], float(speed_max))

            for pixel in range(pixel_width):
                if not counts[pixel]:
                    continue

                mean = sums[pixel] / counts[pixel] if counts[pixel] else 0.0
                minimum = minima[pixel] if minima[pixel] is not None else 0.0

                columns.append((
                    (pixel + 0.5) / pixel_width,
                    minimum,
                    mean,
                    maxima[pixel],
                    unc_counts[pixel],
                    slow_counts[pixel],
                ))

        max_speed = max(
            1.0,
            max((column[3] for column in columns), default=0.0) * 1.15,
        )

        for row in range(6):
            fraction = row / 5
            y = rect.top() + round(fraction * rect.height())
            painter.setPen(grid_pen)
            painter.drawLine(rect.left(), y, rect.right(), y)
            painter.setPen(QColor("#cbd5e1"))
            painter.drawText(6, y + 4, f"{max_speed * (1.0 - fraction):.0f}")

        for pct in range(0, 101, 10):
            x = rect.left() + round((pct / 100.0) * rect.width())
            painter.setPen(grid_pen)
            painter.drawLine(x, rect.top(), x, rect.bottom())
            painter.setPen(label_pen)
            painter.drawText(x - 12, rect.bottom() + 18, f"{pct}%")

        painter.setPen(QPen(QColor("#3d495e"), 1.0))
        painter.drawRect(rect)

        if not any(bucket[1] for bucket in self.visual_buckets):
            painter.setPen(QColor("#8b97ab"))
            message = (
                "Brak próbek odczytu — uruchom skan"
                if self.lang == "pl"
                else "No read samples yet — start a scan"
            )
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, message)
            return

        if not columns:
            painter.setPen(QColor("#8b97ab"))
            message = (
                "Brak danych pozycji LBA lub prędkości"
                if self.lang == "pl"
                else "No valid LBA or throughput data"
            )
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, message)
            return

        # Trzy linie transferu: minimum, średnia i maksimum.
        minimum_points = []
        mean_points = []
        maximum_points = []

        for column in columns:
            x_ratio, minimum, mean, maximum, _unc_count, _slow_count = column
            x = rect.left() + x_ratio * rect.width()

            y_min = rect.bottom() - min(1.0, minimum / max_speed) * rect.height()
            y_mean = rect.bottom() - min(1.0, mean / max_speed) * rect.height()
            y_max = rect.bottom() - min(1.0, maximum / max_speed) * rect.height()

            minimum_points.append(QPointF(x, y_min))
            mean_points.append(QPointF(x, y_mean))
            maximum_points.append(QPointF(x, y_max))

        painter.setBrush(Qt.BrushStyle.NoBrush)

        if len(minimum_points) >= 2:
            painter.setPen(QPen(QColor("#f59e0b"), 1.5))
            painter.drawPolyline(QPolygonF(minimum_points))

            painter.setPen(QPen(QColor("#38bdf8"), 2.0))
            painter.drawPolyline(QPolygonF(mean_points))

            painter.setPen(QPen(QColor("#22c55e"), 1.5))
            painter.drawPolyline(QPolygonF(maximum_points))



# Zachowujemy nazwę kompatybilnościową, gdyby ktoś importował LatencyPlotCanvas
LatencyPlotCanvas = ThroughputSurfaceCanvas


class ChartTab(QWidget):
    def __init__(self, tr: Translator, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tr = tr

        self._last_surface_analysis_time = 0.0
        self._surface_analysis_interval = 5.0
        self._surface_analysis_ready = False
        self._surface_analysis_finalized = False
        self._cached_uniformity_pct = 0.0
        self._cached_surface_profile = None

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
        self.lbl_uniformity = QLabel()
        self.lbl_block = QLabel()
        self.lbl_profile = QLabel()
        for lbl in (
            self.lbl_count,
            self.lbl_avg,
            self.lbl_max,
            self.lbl_speed_min,
            self.lbl_speed_max,
            self.lbl_speed_avg,
            self.lbl_uniformity,
            self.lbl_block,
            self.lbl_profile,
        ):
            stats_row.addWidget(lbl)
        stats_row.addStretch()

        layout.addLayout(stats_row)

        self.lbl_surface_summary = QLabel()
        self.lbl_surface_summary.setObjectName("MutedLabel")
        self.lbl_surface_summary.setWordWrap(True)
        layout.addWidget(self.lbl_surface_summary)

        self.canvas = ThroughputSurfaceCanvas()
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
            title = "Jak czytać wykres prędkości po powierzchni"
            body = (
                "<b>Wykres prędkości odczytu względem powierzchni dysku:</b><br>"
                "• <b>Oś pionowa (MB/s)</b>: prędkość odczytu; skala rośnie w górę tylko wtedy, "
                "gdy odczyty przekroczą bieżący pułap.<br>"
                "• <b>Oś pozioma (% oraz GB)</b>: wykres narasta od lewej zgodnie z postępem skanu — "
                "wcześniejsze fragmenty pozostają na swoim miejscu, a na końcu wyróżniona jest część robocza.<br>"
                "• <b>Trzy linie transferu</b>: niebieska przedstawia średnią prędkość odczytu, "
                "zielona maksymalną, a pomarańczowa minimalną prędkość w danym fragmencie powierzchni.<br>"
                "• <b>Strefy powierzchni i próg &gt;20%</b>: podsumowanie pokazuje udział powierzchni w strefach "
                "prędkości; gdy ponad 20% powierzchni ma wyraźnie obniżoną wydajność, pojawia się sugestia "
                "odświeżenia / TRIM lub wyzerowania nośnika.<br>"

            )
        else:
            title = "How to Read the Surface Throughput Chart"
            body = (
                "<b>Read throughput vs. scanned surface:</b><br>"
                "• <b>Vertical axis (MB/s)</b>: read speed; Y scale increases only when readings "
                "exceed the current ceiling.<br>"
                "• <b>Horizontal axis (% and GB)</b>: plotted left-to-right with scan progress — "
                "earlier segments stay in place while the active working front advances.<br>"
                "• <b>Three throughput lines</b>: blue shows average read speed, green shows "
                "maximum speed, and orange shows minimum speed for each surface segment.<br>"
                "• <b>Surface bands &amp; &gt;20% threshold</b>: summary shows share across speed bands; "
                "if over 20% of the surface is noticeably degraded, a refresh/TRIM or zero-fill suggestion appears.<br>"

            )
        QMessageBox.information(self, title, body)
    def render(self, snap: dict[str, Any]) -> None:
        self.lbl_header.setText(self.tr.t("chart_header"))
        if hasattr(self, "btn_chart_help"):
            self.btn_chart_help.setToolTip("Jak czytać wykres" if self.tr.lang == "pl" else "How to read the chart")
        self.lbl_sub.setText(self.tr.t("chart_sub"))

        samples: list[ScanSample] = snap.get("samples", [])
        selected_dev = str(snap.get("selected_device") or "")
        dev_size_gb = 0.0
        for d in snap.get("disks") or []:
            d_path = str(getattr(d, "path", "") or (d.get("path") if isinstance(d, dict) else "") or "")
            if selected_dev and d_path == selected_dev:
                raw_sz = getattr(d, "size_gb", None) if not isinstance(d, dict) else d.get("size_gb")
                try:
                    dev_size_gb = float(raw_sz or 0.0)
                except (TypeError, ValueError):
                    dev_size_gb = 0.0
                break

        progress_pct = float(snap.get("progress_pct") or 0.0)
        device_size_bytes = 0
        if selected_dev:
            try:
                dev_name = os.path.basename(selected_dev)
                size_path = f"/sys/class/block/{dev_name}/size"
                with open(size_path, "r", encoding="ascii") as size_file:
                    device_size_bytes = int(size_file.read().strip()) * 512
            except (OSError, ValueError):
                device_size_bytes = int(dev_size_gb * 1_000_000_000)

        random_mode = bool(snap.get("random_sample_count"))

        self.canvas.set_samples(
            samples,
            progress_pct=progress_pct,
            device_size_gb=dev_size_gb,
            lang=str(snap.get("lang") or self.tr.lang),
            device_size_bytes=device_size_bytes,
            random_mode=random_mode,
            visual_buckets=snap.get("visual_buckets", ()),
        )

        stats = snap.get("statistics") or {}
        count = int(stats.get("sample_count", len(samples)))
        latency_sum = float(stats.get("latency_sum", 0.0))
        avg = latency_sum / count if count else 0.0
        max_val = float(stats.get("latency_max", 0.0))

        has_incremental_stats = "positive_speed_count" in stats
        positive_count = int(stats.get("positive_speed_count", 0))
        positive_sum = float(stats.get("positive_speed_sum", 0.0))

        if not has_incremental_stats:
            positive_count = sum(
                1 for sample in samples
                if sample.throughput_mbs > 0.05
            )
            positive_sum = sum(
                float(sample.throughput_mbs)
                for sample in samples
                if sample.throughput_mbs > 0.05
            )

        s_avg = positive_sum / positive_count if positive_count else 0.0
        s_max = float(stats.get("speed_max", 0.0))

        if positive_count > 1:
            s_min = float(stats.get("speed_min_after_first", 0.0))
        elif positive_count == 1:
            s_min = s_max
        else:
            s_min = 0.0

        # Pełna analiza historii wykonywana maksymalnie co 5 sekund.
        # Przełączenie karty lub wymuszenie renderowania nie wymusza
        # ponownego sortowania historii.
        now = time.monotonic()
        scan_running = bool(snap.get("scan_running", False))
        scan_completed = bool(snap.get("scan_completed", False))

        if scan_running:
            self._surface_analysis_finalized = False

        analysis_due = (
            not self._surface_analysis_ready
            or now - self._last_surface_analysis_time
            >= self._surface_analysis_interval
            or (
                scan_completed
                and not scan_running
                and not self._surface_analysis_finalized
            )
        )

        if analysis_due:
            positive_speeds = [
                float(sample.throughput_mbs)
                for sample in samples
                if sample.throughput_mbs > 0.05
            ]

            self._cached_uniformity_pct = compute_uniformity_pct(
                positive_speeds
            )
            self._cached_surface_profile = compute_surface_speed_profile(
                positive_speeds
            )
            self._last_surface_analysis_time = now
            self._surface_analysis_ready = True

            if scan_completed and not scan_running:
                self._surface_analysis_finalized = True

        unif_pct = self._cached_uniformity_pct
        surf_prof = self._cached_surface_profile
        has_positive_speeds = (
            positive_count > 0
            or (
                not has_incremental_stats
                and self._cached_surface_profile is not None
                and self._cached_surface_profile["peak_ref"] > 0
            )
        )

        if has_positive_speeds and surf_prof is not None:
            prog = float(snap.get("progress_pct") or 0.0) if isinstance(snap, dict) else 0.0
            is_finished = prog >= 99.9
            has_anomaly = False
            is_construction = False

            if self.tr.lang == "pl":
                summary_txt = (
                    f"<b>Strefy powierzchni:</b> szczyt ~{surf_prof['high_pct']:.1f}% ({surf_prof['high_avg']:.0f} MB/s) · "
                    f"średnie {surf_prof['mid_pct']:.1f}% ({surf_prof['mid_avg']:.0f} MB/s) · "
                    f"niskie {surf_prof['low_pct']:.1f}% ({surf_prof['low_avg']:.0f} MB/s)"
                )
                if is_construction:
                    summary_txt += (
                        " — <b>KAT:</b> przebieg odpowiada prawdopodobnie buforowi / konstrukcji nośnika lub połączenia."
                    )
                if has_anomaly:
                    summary_txt += (
                        " — <b>KAT (anomalia):</b> wykryto odchylenie wymagające diagnostyki (sprawdź LBA, S.M.A.R.T. i logi)."
                    )
                elif is_finished and surf_prof["degraded_over_20pct"] and not is_construction:
                    summary_txt += (
                        " — <b>Uwaga (&gt;20% poniżej szczytu):</b> po zakończeniu skanu bez potwierdzonej anomalii "
                        "warto sprawdzić diagnostykę i ewentualne czynności serwisowe nośnika."
                    )
            else:
                summary_txt = (
                    f"<b>Surface bands:</b> peak ~{surf_prof['high_pct']:.1f}% ({surf_prof['high_avg']:.0f} MB/s) · "
                    f"mid {surf_prof['mid_pct']:.1f}% ({surf_prof['mid_avg']:.0f} MB/s) · "
                    f"low {surf_prof['low_pct']:.1f}% ({surf_prof['low_avg']:.0f} MB/s)"
                )
                if is_construction:
                    summary_txt += (
                        " — <b>KAT:</b> profile likely reflects drive buffer/design or connection characteristics."
                    )
                if has_anomaly:
                    summary_txt += (
                        " — <b>KAT (anomaly):</b> detected a pattern requiring diagnostics (check LBA, S.M.A.R.T., and logs)."
                    )
                elif is_finished and surf_prof["degraded_over_20pct"] and not is_construction:
                    summary_txt += (
                        " — <b>Notice (&gt;20% below peak):</b> scan complete without confirmed anomaly; "
                        "review diagnostics and any service actions carefully."
                    )
            self.lbl_surface_summary.setText(summary_txt)
        else:
            self.lbl_surface_summary.setText("")

        self.lbl_count.setText(self.tr.t("chart_samples_count", count=count))
        self.lbl_avg.setText(self.tr.t("chart_avg_lat", avg=avg))
        self.lbl_max.setText(self.tr.t("chart_max_lat", max_val=max_val))

        blk_bytes = int(snap.get("block_size") or 0)
        blk_txt = (
            f"{blk_bytes // 1024} KiB"
            if 0 < blk_bytes < 1024 * 1024
            else (f"{blk_bytes // (1024 * 1024)} MiB" if blk_bytes >= 1024 * 1024 else "-")
        )
        prof_txt = str(snap.get("profile_label") or "-")
        thr_val = float(snap.get("slow_threshold_ms") or 0.0)

        if self.tr.lang == "pl":
            self.lbl_speed_min.setText(f"<b>Min:</b> {s_min:.1f} MB/s")
            self.lbl_speed_max.setText(f"<b>Max:</b> {s_max:.1f} MB/s")
            self.lbl_speed_avg.setText(f"<b>Śr.:</b> {s_avg:.1f} MB/s")
            self.lbl_uniformity.setText(f"<b>Równomierność:</b> {unif_pct:.1f}%")
            self.lbl_block.setText(f"<b>Blok:</b> {blk_txt}")
            self.lbl_profile.setText(f"<b>Profil:</b> {prof_txt} ({thr_val:.1f} ms)")
        else:
            self.lbl_speed_min.setText(f"<b>Min:</b> {s_min:.1f} MB/s")
            self.lbl_speed_max.setText(f"<b>Max:</b> {s_max:.1f} MB/s")
            self.lbl_speed_avg.setText(f"<b>Avg:</b> {s_avg:.1f} MB/s")
            self.lbl_uniformity.setText(f"<b>Uniformity:</b> {unif_pct:.1f}%")
            self.lbl_block.setText(f"<b>Block:</b> {blk_txt}")
            self.lbl_profile.setText(f"<b>Profile:</b> {prof_txt} ({thr_val:.1f} ms)")

        thresholds = _chart_thresholds(
            block_size=blk_bytes or 65536,
            slow_threshold_ms=thr_val,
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
        stored_buckets = snap.get("buckets") or {}
        counts = [
            int(stored_buckets.get(key, 0))
            for key in ("<=5ms", "<=20ms", "<=50ms", "<=150ms", ">150ms", "UNC")
        ]

        for idx, ((base_key, _color_hex), dyn_key, cnt) in enumerate(zip(LEGEND_SPECS, dyn_keys, counts)):
            lbl = self.bucket_labels.get(base_key)
            if lbl is not None:
                lbl.setText(f"<b>{dyn_key}</b>: {cnt}")
            elif idx < len(self.bucket_labels):
                ordered_lbl = list(self.bucket_labels.values())[idx]
                ordered_lbl.setText(f"<b>{dyn_key}</b>: {cnt}")
