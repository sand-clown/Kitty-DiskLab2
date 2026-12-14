from device_profile import detect_device_profile
from datetime import datetime, timedelta
from typing import Any
import time

from PySide6.QtCore import Qt, QTimer, Signal, QTimer
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from data_layer.models import ScanSample
from i18n import Translator

LEGEND_SPECS: list[tuple[str, str]] = [
    ("<=5ms", "#22c55e"),
    ("<=20ms", "#0ea5e9"),
    ("<=50ms", "#eab308"),
    ("<=150ms", "#f97316"),
    (">150ms", "#a855f7"),
    ("UNC", "#ef4444"),
]


def scaled_latency_thresholds(
    block_size: int = 65536,
    slow_threshold_ms: float = 0.0,
) -> tuple[float, float, float, float]:
    """Przelicza progi (t1, t2, t3, t4) w ms dla zadanego rozmiaru bloku i progu kalibracji."""
    bs = max(4096, int(block_size or 65536))
    size_scale = max(1.0, (bs / 65536.0) ** 0.55)
    t1 = 5.0 * size_scale
    t2 = 20.0 * size_scale
    t3 = 50.0 * size_scale
    t4 = 150.0 * size_scale

    if slow_threshold_ms and slow_threshold_ms > 0:
        # Próg wolnego odczytu wiążemy z okolicą t3 (żółty/pomarańczowy)
        cal_ratio = max(0.5, min(4.0, float(slow_threshold_ms) / max(1.0, t3)))
        t1 *= cal_ratio
        t2 *= cal_ratio
        t3 *= cal_ratio
        t4 *= cal_ratio

    return (
        round(t1, 1),
        round(t2, 1),
        round(t3, 1),
        round(t4, 1),
    )


def bucket_keys_for_thresholds(thresholds: tuple[float, float, float, float]) -> list[str]:
    t1, t2, t3, t4 = thresholds
    return [
        f"<={t1:g}ms",
        f"<={t2:g}ms",
        f"<={t3:g}ms",
        f"<={t4:g}ms",
        f">{t4:g}ms",
        "UNC",
    ]


def _sample_color(
    sample: ScanSample,
    thresholds: tuple[float, float, float, float] = (5.0, 20.0, 50.0, 150.0),
) -> QColor:
    if sample.status == "UNC":
        return QColor("#ef4444")
    t1, t2, t3, t4 = thresholds
    if sample.latency_ms <= t1:
        return QColor("#22c55e")
    if sample.latency_ms <= t2:
        return QColor("#0ea5e9")
    if sample.latency_ms <= t3:
        return QColor("#eab308")
    if sample.latency_ms <= t4:
        return QColor("#f97316")
    return QColor("#a855f7")


class SectorGridCanvas(QWidget):
    """Siatka bloków skanowania o dynamicznej wysokości z obsługą kliknięcia i odkliknięcia bloku."""

    selectionChanged = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.samples: list[ScanSample] = []
        self.selected_index: int | None = None
        self.cell_size = 16
        self.gap = 3
        self.margin = 4
        self.setMinimumHeight(260)
        self.thresholds: tuple[float, float, float, float] = (5.0, 20.0, 50.0, 150.0)

    def _cols_for_width(self, width: int | None = None) -> int:
        w = self.width() if width is None else width
        step = self.cell_size + self.gap
        return max(1, (max(1, w - 2 * self.margin) + self.gap) // step)

    def _recalc_height(self, width: int | None = None) -> None:
        cols = self._cols_for_width(width)
        count = len(self.samples)
        rows = max(1, (count + cols - 1) // cols) if count > 0 else 1
        step = self.cell_size + self.gap
        needed_h = 2 * self.margin + rows * step - self.gap
        self.setMinimumHeight(max(260, needed_h))

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._recalc_height(event.size().width())
        self.update()

    def set_samples(self, samples: list[ScanSample]) -> None:
        self.samples = samples
        if self.selected_index is not None and self.selected_index >= len(samples):
            self.selected_index = None
        self._recalc_height()
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if not self.samples:
            if self.selected_index is not None:
                self.selected_index = None
                self.selectionChanged.emit(None)
                self.update()
            return

        step = self.cell_size + self.gap
        cols = self._cols_for_width()
        px = event.position().x() - self.margin
        py = event.position().y() - self.margin

        if px < 0 or py < 0:
            if self.selected_index is not None:
                self.selected_index = None
                self.selectionChanged.emit(None)
                self.update()
            return

        in_x = (int(px) % step) < self.cell_size
        in_y = (int(py) % step) < self.cell_size
        col = int(px) // step
        row = int(py) // step

        if col < 0 or row < 0 or col >= cols or not (in_x and in_y):
            if self.selected_index is not None:
                self.selected_index = None
                self.selectionChanged.emit(None)
                self.update()
            return

        idx = row * cols + col
        if idx < len(self.samples):
            if self.selected_index == idx:
                self.selected_index = None
            else:
                self.selected_index = idx
            self.selectionChanged.emit(self.selected_index)
            self.update()
        elif self.selected_index is not None:
            self.selected_index = None
            self.selectionChanged.emit(None)
            self.update()

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#11151d"))

        if not self.samples:
            painter.end()
            return

        step = self.cell_size + self.gap
        cols = self._cols_for_width()
        clip_rect = event.rect() if event is not None else self.rect()
        first_row = max(0, (clip_rect.top() - self.margin) // step)
        last_row = max(first_row, (clip_rect.bottom() - self.margin) // step + 1)

        start_idx = first_row * cols
        end_idx = min(len(self.samples), (last_row + 1) * cols)

        for idx in range(start_idx, end_idx):
            sample = self.samples[idx]
            row = idx // cols
            col = idx % cols
            x = self.margin + col * step
            y = self.margin + row * step

            painter.fillRect(x, y, self.cell_size, self.cell_size, _sample_color(sample, self.thresholds))

            if idx == self.selected_index:
                painter.setPen(QPen(QColor("#ffffff"), 2))
                painter.drawRect(x - 1, y - 1, self.cell_size + 2, self.cell_size + 2)

        painter.end()


class GridTab(QWidget):
    def __init__(self, tr: Translator, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tr = tr
        self._pending_scroll_bottom = False
        self._eta_anchor_avg: float | None = None
        self._eta_stable_since: float | None = None
        self._eta_last_scan_start: float | None = None
        self._eta_stabilized: bool = False
        self._eta_prev_running: bool = False
        self._acc_cursor = 0
        self._acc_thresholds = None
        self._acc_sum_lat = 0.0
        self._acc_sum_speed = 0.0
        self._acc_speed_count = 0
        self._acc_min_speed = 0.0
        self._acc_min_tail_speed = None
        self._acc_first_speed = None
        self._acc_max_speed = 0.0
        self._acc_unc_cnt = 0
        self._acc_slow_cnt = 0
        self._acc_buckets = [0] * 6


        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        self._scan_start_ts: float | None = None
        self._scan_prev_count: int = 0

        top = QHBoxLayout()
        live_box = QVBoxLayout()
        live_box.setSpacing(4)

        self.lbl_live_analysis = QLabel()
        self.lbl_live_analysis.setWordWrap(True)

        timing_row = QHBoxLayout()
        timing_row.setSpacing(14)
        self.lbl_time_start = QLabel()
        self.lbl_time_elapsed = QLabel()
        self.lbl_time_avg = QLabel()
        self.lbl_time_eta = QLabel()
        for w in (self.lbl_time_start, self.lbl_time_elapsed, self.lbl_time_avg, self.lbl_time_eta):
            w.setObjectName("MutedLabel")
            timing_row.addWidget(w)
        timing_row.addStretch()

        live_box.addWidget(self.lbl_live_analysis)
        live_box.addLayout(timing_row)

        self.chk_autoscroll = QCheckBox()
        self.chk_autoscroll.setChecked(True)
        self.chk_autoscroll.toggled.connect(self._on_autoscroll_toggled)

        top.addLayout(live_box, 1)
        top.addWidget(self.chk_autoscroll)
        layout.addLayout(top)

        stats_bar = QFrame()
        stats_bar.setObjectName("PanelCard")
        stats_layout = QHBoxLayout(stats_bar)
        stats_layout.setContentsMargins(10, 6, 10, 6)
        stats_layout.setSpacing(16)
        self.lbl_speed_min = QLabel()
        self.lbl_speed_max = QLabel()
        self.lbl_speed_avg = QLabel()
        self.lbl_count = QLabel()
        stats_layout.addWidget(self.lbl_speed_min)
        stats_layout.addWidget(self.lbl_speed_max)
        stats_layout.addWidget(self.lbl_speed_avg)
        stats_layout.addStretch()
        stats_layout.addWidget(self.lbl_count)
        layout.addWidget(stats_bar)

        legend_bar = QFrame()
        legend_bar.setObjectName("PanelCard")
        legend_layout = QHBoxLayout(legend_bar)
        legend_layout.setContentsMargins(10, 6, 10, 6)
        legend_layout.setSpacing(12)
        self._legend_labels: dict[str, QLabel] = {}
        for bucket_key, color_hex in LEGEND_SPECS:
            item_wrap = QHBoxLayout()
            item_wrap.setSpacing(5)
            swatch = QLabel()
            swatch.setFixedSize(12, 12)
            swatch.setStyleSheet(
                f"background-color: {color_hex}; border-radius: 2px; border: 1px solid #263042;"
            )
            lbl = QLabel(f"{bucket_key}: 0")
            self._legend_labels[bucket_key] = lbl
            item_wrap.addWidget(swatch)
            item_wrap.addWidget(lbl)
            legend_layout.addLayout(item_wrap)
        legend_layout.addStretch()
        layout.addWidget(legend_bar)

        body = QHBoxLayout()
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid_canvas = SectorGridCanvas()
        self.grid_canvas.selectionChanged.connect(self._on_canvas_selection_changed)
        self.scroll_area.setWidget(self.grid_canvas)
        vbar = self.scroll_area.verticalScrollBar()
        vbar.rangeChanged.connect(self._on_vbar_range_changed)
        body.addWidget(self.scroll_area, stretch=3)

        inspector = QFrame()
        inspector.setObjectName("PanelCard")
        inspector.setFixedWidth(250)
        insp_layout = QVBoxLayout(inspector)
        self.lbl_inspector = QLabel()
        self.lbl_inspector.setWordWrap(True)
        insp_layout.addWidget(self.lbl_inspector)
        insp_layout.addStretch()
        body.addWidget(inspector)

        layout.addLayout(body, stretch=1)

    def _on_canvas_selection_changed(self, _idx: int | None) -> None:
        snap = getattr(self, "_last_snap", None)
        if snap is not None:
            self.render(snap)
        else:
            self.lbl_inspector.setText(self.tr.t("grid_inspector_empty"))

    def _on_autoscroll_toggled(self, checked: bool) -> None:
        if checked:
            self._pending_scroll_bottom = True
            self._scroll_to_bottom_now()
        else:
            self._pending_scroll_bottom = False

    def _on_vbar_range_changed(self, _min_val: int, max_val: int) -> None:
        if self.chk_autoscroll.isChecked():
            vbar = self.scroll_area.verticalScrollBar()
            vbar.setValue(max_val)
            self._pending_scroll_bottom = False

    def _scroll_to_bottom_now(self) -> None:
        if not self.chk_autoscroll.isChecked():
            return
        vbar = self.scroll_area.verticalScrollBar()
        vbar.setValue(vbar.maximum())
        QTimer.singleShot(0, lambda: vbar.setValue(vbar.maximum()) if self.chk_autoscroll.isChecked() else None)

    def _reset_stats_acc(self) -> None:
        self._acc_cursor = 0
        self._acc_thresholds = None
        self._acc_sum_lat = 0.0
        self._acc_sum_speed = 0.0
        self._acc_speed_count = 0
        self._acc_min_speed = 0.0
        self._acc_min_tail_speed = None
        self._acc_first_speed = None
        self._acc_max_speed = 0.0
        self._acc_unc_cnt = 0
        self._acc_slow_cnt = 0
        self._acc_buckets = [0] * 6

    def _sync_stats_acc(self, samples: list[ScanSample], thresholds: tuple[float, float, float, float]) -> None:
        n = len(samples)
        if n < self._acc_cursor or self._acc_thresholds != thresholds:
            self._reset_stats_acc()
            self._acc_thresholds = thresholds
        if n == 0 or self._acc_cursor >= n:
            return
        t1, t2, t3, t4 = thresholds
        for idx in range(self._acc_cursor, n):
            it = samples[idx]
            lat = float(getattr(it, "latency_ms", 0.0) or 0.0)
            spd = float(it.throughput_mbs) if hasattr(it, "throughput_mbs") else -1.0
            st = getattr(it, "status", "OK")
            self._acc_sum_lat += lat
            if spd >= 0.0:
                if self._acc_speed_count == 0:
                    self._acc_first_speed = spd
                    self._acc_max_speed = spd
                else:
                    tail = self._acc_min_tail_speed
                    if tail is None or spd < tail:
                        self._acc_min_tail_speed = spd
                    if spd > self._acc_max_speed:
                        self._acc_max_speed = spd
                self._acc_sum_speed += spd
                self._acc_speed_count += 1
            if st == "UNC":
                self._acc_unc_cnt += 1
                self._acc_buckets[5] += 1
            else:
                if lat > t3:
                    self._acc_slow_cnt += 1
                if lat <= t1: self._acc_buckets[0] += 1
                elif lat <= t2: self._acc_buckets[1] += 1
                elif lat <= t3: self._acc_buckets[2] += 1
                elif lat <= t4: self._acc_buckets[3] += 1
                else: self._acc_buckets[4] += 1
        if self._acc_speed_count == 0: self._acc_min_speed = 0.0
        elif self._acc_min_tail_speed is not None: self._acc_min_speed = self._acc_min_tail_speed
        else: self._acc_min_speed = self._acc_first_speed or 0.0
        self._acc_cursor = n
    def _update_speed_and_legend(self, snap: dict[str, Any], samples: list[ScanSample]) -> None:
        is_pl = self.tr.lang == "pl"
        _thr = scaled_latency_thresholds(block_size=int(snap.get("block_size") or 65536), slow_threshold_ms=float(snap.get("slow_threshold_ms") or 0.0))
        self._sync_stats_acc(samples, _thr)
        if self._acc_speed_count > 0:
            s_min, s_max, s_avg = self._acc_min_speed, self._acc_max_speed, self._acc_sum_speed / self._acc_speed_count
        else:
            s_min = s_max = s_avg = 0.0

        if is_pl:
            self.lbl_speed_min.setText(f"<b>Min:</b> {s_min:.1f} MB/s")
            self.lbl_speed_max.setText(f"<b>Max:</b> {s_max:.1f} MB/s")
            self.lbl_speed_avg.setText(f"<b>Śr.:</b> {s_avg:.1f} MB/s")
            blk_b = int(snap.get("block_size") or 0)
            blk_s = f"{blk_b // 1024} KiB" if 0 < blk_b < 1024 * 1024 else (f"{blk_b // (1024 * 1024)} MiB" if blk_b >= 1024 * 1024 else "-")
            prof_lbl = str(snap.get("profile_label") or "-")
            thr_ms = float(snap.get("slow_threshold_ms") or 0.0)
            self.lbl_count.setText(f"<b>Bloki:</b> {len(samples)}  |  <b>Blok:</b> {blk_s}  |  <b>{prof_lbl}</b> ({thr_ms:.1f} ms)")
        else:
            self.lbl_speed_min.setText(f"<b>Min:</b> {s_min:.1f} MB/s")
            self.lbl_speed_max.setText(f"<b>Max:</b> {s_max:.1f} MB/s")
            self.lbl_speed_avg.setText(f"<b>Avg:</b> {s_avg:.1f} MB/s")
            blk_b = int(snap.get("block_size") or 0)
            blk_s = f"{blk_b // 1024} KiB" if 0 < blk_b < 1024 * 1024 else (f"{blk_b // (1024 * 1024)} MiB" if blk_b >= 1024 * 1024 else "-")
            prof_lbl = str(snap.get("profile_label") or "-")
            thr_ms = float(snap.get("slow_threshold_ms") or 0.0)
            self.lbl_count.setText(f"<b>Blocks:</b> {len(samples)}  |  <b>Block:</b> {blk_s}  |  <b>{prof_lbl}</b> ({thr_ms:.1f} ms)")

        thresholds = scaled_latency_thresholds(
            block_size=int(snap.get("block_size") or 65536),
            slow_threshold_ms=float(snap.get("slow_threshold_ms") or 0.0),
        )
        self.grid_canvas.thresholds = thresholds
        t1, t2, t3, t4 = thresholds
        labels = bucket_keys_for_thresholds(thresholds)
        thresholds = _thr
        self.grid_canvas.thresholds = thresholds
        labels = bucket_keys_for_thresholds(thresholds)
        counts = self._acc_buckets
        for (base_key, _color_hex), label_txt, cnt in zip(LEGEND_SPECS, labels, counts):
            lbl = self._legend_labels.get(base_key)
            if lbl is not None:
                lbl.setText(f"{label_txt}: {cnt}")

    @staticmethod
    def _fmt_duration(seconds: float) -> str:
        sec = max(0, int(seconds))
        h = sec // 3600
        m = (sec % 3600) // 60
        s = sec % 60
        return f"{h:02d}:{m:02d}:{s:02d}"

    def _update_live_analysis_and_times(
        self,
        snap: dict[str, Any],
        samples: list[ScanSample],
        thresholds: tuple[float, float, float, float],
    ) -> None:
        is_pl = self.tr.lang == "pl"
        count = len(samples)
        running = bool(snap.get("scan_running"))

        # Reset zegara gdy startuje nowy przebieg (liczba próbek spadła lub start od 0)
        if count == 0 or count < self._scan_prev_count or (running and self._scan_start_ts is None):
            if count > 0 and self._scan_start_ts is None:
                self._scan_start_ts = time.time()
            elif count == 0 and not running:
                self._scan_start_ts = None
        if count > 0 and self._scan_start_ts is None:
            self._scan_start_ts = time.time()
        self._scan_prev_count = count

        raw_start = snap.get("scan_started_at") or snap.get("started_at")
        if isinstance(raw_start, (int, float)) and raw_start > 0:
            start_ts = float(raw_start)
            self._scan_start_ts = start_ts
        else:
            start_ts = self._scan_start_ts

        now_ts = time.time()
        elapsed_sec = max(0.0, now_ts - start_ts) if (start_ts is not None and count > 0) else 0.0
        start_txt = datetime.fromtimestamp(start_ts).strftime("%H:%M:%S") if (start_ts is not None and count > 0) else "--:--:--"
        elapsed_txt = self._fmt_duration(elapsed_sec) if count > 0 else "--:--:--"

        self._sync_stats_acc(samples, thresholds)
        if count > 0:
            avg_lat_ms = self._acc_sum_lat / count
            avg_speed = (self._acc_sum_speed / self._acc_speed_count) if self._acc_speed_count > 0 else 0.0
            unc_cnt = self._acc_unc_cnt
            slow_cnt = self._acc_slow_cnt
            slow_ratio = slow_cnt / count
        else:
            avg_lat_ms = avg_speed = 0.0; unc_cnt = slow_cnt = 0; slow_ratio = 0.0
        total_blocks = int(
            snap.get("total_blocks")
            or snap.get("estimated_blocks")
            or snap.get("scan_total_blocks")
            or 0
        )
        blk_size = int(snap.get("block_size") or 0)
        total_size = int(
            snap.get("total_size")
            or snap.get("device_size")
            or snap.get("size_bytes")
            or snap.get("capacity_bytes")
            or snap.get("scan_span")
            or 0
        )
        if total_size <= 0:
            parent_win = self.window()
            for obj in (snap.get("store"), getattr(parent_win, "store", None), parent_win):
                if obj is None:
                    continue
                for attr in ("total_size", "device_size", "size_bytes", "capacity_bytes", "scan_span"):
                    val = getattr(obj, attr, 0)
                    if isinstance(val, (int, float)) and val > 0:
                        total_size = int(val)
                        break
                if total_size > 0:
                    break

        if total_blocks <= 0 and total_size > 0 and blk_size > 0:
            total_blocks = max(count, (total_size + blk_size - 1) // blk_size)

        progress_pct = float(snap.get("progress_pct") or 0.0)
        if total_blocks <= 0 and count > 0 and 0.0 < progress_pct < 100.0:
            total_blocks = max(count, int(round(count / (progress_pct / 100.0))))

        scan_start = snap.get("scan_start") if "scan_start" in snap else locals().get("raw_start")
        if scan_start is not None and scan_start != self._eta_last_scan_start:
            self._eta_last_scan_start = scan_start
            self._eta_anchor_avg = avg_lat_ms if avg_lat_ms > 0 else None
            self._eta_stable_since = now_ts if avg_lat_ms > 0 else None
            self._eta_stabilized = False

        # Wyjście z pauzy (wcześniej nie działał, teraz działa) -> pojedyncza ponowna stabilizacja
        if running and not self._eta_prev_running and count > 0:
            self._eta_anchor_avg = avg_lat_ms if avg_lat_ms > 0 else None
            self._eta_stable_since = now_ts if avg_lat_ms > 0 else None
            self._eta_stabilized = False
        self._eta_prev_running = bool(running)

        stable_sec = 0.0
        if not self._eta_stabilized and count > 0 and avg_lat_ms > 0:
            if self._eta_anchor_avg is None or self._eta_stable_since is None:
                self._eta_anchor_avg = avg_lat_ms
                self._eta_stable_since = now_ts
            else:
                lower = self._eta_anchor_avg * 0.90
                upper = self._eta_anchor_avg * 1.10
                if lower <= avg_lat_ms <= upper:
                    stable_sec = max(0.0, now_ts - self._eta_stable_since)
                    if stable_sec >= 20.0:
                        self._eta_stabilized = True
                else:
                    # Odchylenie w trakcie początkowej/popauzowej stabilizacji przesuwa kotwicę czasu,
                    # ale gdy już osiągnie 20s w paśmie +-10%, nie wraca już do stabilizacji.
                    self._eta_anchor_avg = avg_lat_ms
                    self._eta_stable_since = now_ts
                    stable_sec = 0.0

        is_eta_ready = self._eta_stabilized or (not running and count > 0)

        if count > 0 and elapsed_sec > 0.05 and is_eta_ready:
            sec_per_block = elapsed_sec / count
            if total_blocks > 0:
                eff_total = max(total_blocks, count)
                est_total_sec = sec_per_block * eff_total
                rem_sec = max(0.0, est_total_sec - elapsed_sec)
                est_total_txt = self._fmt_duration(est_total_sec)
                if not running and count >= total_blocks:
                    eta_txt = datetime.fromtimestamp(now_ts).strftime("%H:%M:%S")
                else:
                    eta_txt = (datetime.fromtimestamp(now_ts) + timedelta(seconds=rem_sec)).strftime("%H:%M:%S")
            else:
                est_total_txt = "--:--:--"
                eta_txt = "--:--:--"
        elif count > 0 and elapsed_sec > 0.05:
            rem_stab = max(0, int(round(20.0 - stable_sec)))
            stab_label = f"stab. {rem_stab}s" if is_pl else f"stab. {rem_stab}s"
            est_total_txt = stab_label
            eta_txt = stab_label
        else:
            est_total_txt = "--:--:--"
            eta_txt = "--:--:--"

        if is_pl:
            self.lbl_time_start.setText(f"<b>Start:</b> {start_txt}")
            self.lbl_time_elapsed.setText(f"<b>Czas skanu:</b> {elapsed_txt}")
            self.lbl_time_avg.setText(f"<b>Śr. blok / szac. łączny:</b> {avg_lat_ms:.1f} ms / {est_total_txt}")
            self.lbl_time_eta.setText(f"<b>Koniec (~):</b> {eta_txt}")
        else:
            self.lbl_time_start.setText(f"<b>Start:</b> {start_txt}")
            self.lbl_time_elapsed.setText(f"<b>Elapsed:</b> {elapsed_txt}")
            self.lbl_time_avg.setText(f"<b>Avg block / est. total:</b> {avg_lat_ms:.1f} ms / {est_total_txt}")
            self.lbl_time_eta.setText(f"<b>ETA:</b> {eta_txt}")

        if count == 0:
            verdict = (
                "<b>Analiza:</b> Oczekiwanie na próbki odczytu..."
                if is_pl
                else "<b>Analysis:</b> Waiting for read samples..."
            )
        elif unc_cnt > 0:
            verdict = (
                f"<b>Analiza:</b> Wykryto błędy odczytu (UNC: {unc_cnt}) — śr. {avg_lat_ms:.1f} ms, {avg_speed:.1f} MB/s"
                if is_pl
                else f"<b>Analysis:</b> Read errors detected (UNC: {unc_cnt}) — avg {avg_lat_ms:.1f} ms, {avg_speed:.1f} MB/s"
            )
        elif slow_ratio > 0.15:
            verdict = (
                f"<b>Analiza:</b> Częste spowolnienia ({slow_ratio * 100:.1f}% bloków) — śr. {avg_lat_ms:.1f} ms, {avg_speed:.1f} MB/s"
                if is_pl
                else f"<b>Analysis:</b> Frequent slowdowns ({slow_ratio * 100:.1f}% blocks) — avg {avg_lat_ms:.1f} ms, {avg_speed:.1f} MB/s"
            )
        elif slow_ratio > 0.02:
            verdict = (
                f"<b>Analiza:</b> Niewielkie wahania opóźnień ({slow_ratio * 100:.1f}% bloków) — śr. {avg_lat_ms:.1f} ms, {avg_speed:.1f} MB/s"
                if is_pl
                else f"<b>Analysis:</b> Minor latency variations ({slow_ratio * 100:.1f}% blocks) — avg {avg_lat_ms:.1f} ms, {avg_speed:.1f} MB/s"
            )
        else:
            verdict = (
                f"<b>Analiza:</b> Stabilny odczyt — śr. {avg_lat_ms:.1f} ms, {avg_speed:.1f} MB/s"
                if is_pl
                else f"<b>Analysis:</b> Steady read performance — avg {avg_lat_ms:.1f} ms, {avg_speed:.1f} MB/s"
            )
        dev_path = str(snap.get("selected_device") or "")
        model_info = ""
        if dev_path:
            try:
                prof = detect_device_profile(dev_path)
                m_txt = (prof.model or dev_path).strip()
                t_txt = prof.detailed_type_label()
                model_info = f" | <b>{'Dysk' if is_pl else 'Drive'}:</b> {m_txt} ({t_txt})"
            except Exception:
                model_info = f" | <b>{'Dysk' if is_pl else 'Drive'}:</b> {dev_path}"
        self.lbl_live_analysis.setText(verdict + model_info)

    def render(self, snap: dict[str, Any]) -> None:
        self._last_snap = snap
        self.chk_autoscroll.setText(self.tr.t("grid_auto_scroll"))

        samples: list[ScanSample] = snap.get("samples", [])
        prev_len = len(self.grid_canvas.samples)
        thresholds = scaled_latency_thresholds(
            block_size=int(snap.get("block_size") or 65536),
            slow_threshold_ms=float(snap.get("slow_threshold_ms") or 0.0),
        )
        self.grid_canvas.thresholds = thresholds
        self._update_live_analysis_and_times(snap, samples, thresholds)
        prev_len = getattr(self, "_last_samples_len", 0)
        self._last_samples = samples
        self._last_samples_len = len(samples)
        self.grid_canvas.set_samples(samples)
        if self.chk_autoscroll.isChecked() and len(samples) != prev_len:
            self._pending_scroll_bottom = True
            self._scroll_to_bottom_now()
        self._update_speed_and_legend(snap, samples)

        if self.chk_autoscroll.isChecked() and self.grid_canvas.selected_index is None:
            if len(samples) != prev_len or snap.get("scan_running"):
                self._pending_scroll_bottom = True
                self._scroll_to_bottom_now()

        sel_idx = self.grid_canvas.selected_index
        if sel_idx is not None and 0 <= sel_idx < len(samples):
            s = samples[sel_idx]
            is_pl = getattr(self.tr, "lang", "pl") == "pl"
            lba_val = int(getattr(s, "lba", 0) or 0)
            lat_val = float(getattr(s, "latency_ms", 0.0) or 0.0)
            spd_val = float(getattr(s, "throughput_mbs", 0.0) or 0.0)
            st_val = str(getattr(s, "status", "OK") or "OK")

            if lba_val >= 1024 ** 3:
                pos_str = f"{lba_val / (1024 ** 3):.2f} GiB"
            elif lba_val >= 1024 ** 2:
                pos_str = f"{lba_val / (1024 ** 2):.1f} MiB"
            else:
                pos_str = f"{lba_val} B"

            avg_lat = (
                (self._acc_sum_lat / len(samples)) if samples else 0.0
                if samples
                else 0.0
            )
            diff_ms = lat_val - avg_lat
            diff_pct = ((diff_ms / avg_lat) * 100.0) if avg_lat > 0 else 0.0
            sign_ms = "+" if diff_ms >= 0 else ""
            sign_pct = "+" if diff_pct >= 0 else ""
            delta_str = f"{sign_ms}{diff_ms:.1f} ms ({sign_pct}{diff_pct:.0f}%)"

            if "UNC" in st_val.upper() or "ERR" in st_val.upper():
                tip = (
                    "Błąd odczytu bloku — sprawdź stan S.M.A.R.T., okablowanie oraz ewentualne uszkodzone sektory."
                    if is_pl
                    else "Block read error — check S.M.A.R.T. health, cabling, and potential bad sectors."
                )
            elif lat_val > max(avg_lat * 1.5, thresholds[-2] if len(thresholds) >= 2 else 100.0):
                tip = (
                    "Wyraźnie wyższe opóźnienie względem średniej — możliwa wolniejsza strefa dysku lub chwilowy narzut."
                    if is_pl
                    else "Noticeably higher latency than average — possible slower media zone or transient overhead."
                )
            else:
                tip = (
                    "Odczyt w normie w porównaniu do średniej z bieżącego skanu."
                    if is_pl
                    else "Read latency is within normal range relative to the scan average."
                )

            if is_pl:
                card = (
                    f"<b>Blok #{s.index}</b><br>"
                    f"<b>Pozycja / LBA:</b> {pos_str} ({lba_val})<br>"
                    f"<b>Czas odczytu:</b> {lat_val:.1f} ms<br>"
                    f"<b>Przepustowość:</b> {spd_val:.1f} MB/s<br>"
                    f"<b>Status:</b> {st_val}<br>"
                    f"<b>Vs średnia:</b> {delta_str}<br><br>"
                    f"<i>{tip}</i>"
                )
            else:
                card = (
                    f"<b>Block #{s.index}</b><br>"
                    f"<b>Position / LBA:</b> {pos_str} ({lba_val})<br>"
                    f"<b>Latency:</b> {lat_val:.1f} ms<br>"
                    f"<b>Throughput:</b> {spd_val:.1f} MB/s<br>"
                    f"<b>Status:</b> {st_val}<br>"
                    f"<b>Vs average:</b> {delta_str}<br><br>"
                    f"<i>{tip}</i>"
                )
            self.lbl_inspector.setText(card)
        else:
            self.lbl_inspector.setText(self.tr.t("grid_inspector_empty"))
