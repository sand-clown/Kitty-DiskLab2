from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class ScanContext:
    access_mode: str = "sequential"  # "sequential" | "random" | "unknown"
    io_op: str = "read"  # "read" | "write" | "unknown"
    drive_type: str = "unknown"  # "ssd" | "hdd" | "nvme" | "unknown"
    is_usb: bool = False
    connection: str = ""
    rotational: int | None = None
    macacz_confidence: str = ""
    start_lba: int | None = None
    end_lba: int | None = None
    total_bytes: int | None = None
    logical_block_size: int = 512
    profile_label: str = "-"


@dataclass
class DiagnosticLocation:
    lba_start: int | None = None
    lba_end: int | None = None
    surface_pct: float | None = None
    is_exact_surface_order: bool = False
    label: str = "LBA nieustalone"


@dataclass
class DiagnosticFinding:
    classification: str  # "buffer_drop" | "gradual_slope" | "bus_cap" | "sawtooth_unstable" | "local_dips" | "unc_error" | "inconclusive" | "insufficient_data"
    category: str  # "characteristic" | "anomaly" | "undetermined"
    severity: str  # "none" | "info" | "warning" | "critical"
    confidence: float  # 0.0 .. 1.0
    location: DiagnosticLocation
    evidence: dict[str, Any] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)
    rationale_pl: str = ""
    rationale_en: str = ""
    next_step_pl: str = ""
    next_step_en: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d


@dataclass
class KATReport:
    context: dict[str, Any]
    layer1_measurements: dict[str, Any]
    layer2_characteristics: dict[str, Any]
    layer3_diagnostics: list[DiagnosticFinding]
    primary_classification: str
    confidence: float
    limitations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "context": self.context,
            "layer1_measurements": self.layer1_measurements,
            "layer2_characteristics": self.layer2_characteristics,
            "layer3_diagnostics": [f.to_dict() for f in self.layer3_diagnostics],
            "primary_classification": self.primary_classification,
            "confidence": round(self.confidence, 2),
            "limitations": list(self.limitations),
        }


class klasyfikator_anomali_transferu:
    """Trójwarstwowy klasyfikator KAT: (1) pomiary, (2) charakterystyka, (3) wnioski diagnostyczne."""

    def __init__(self, min_samples: int = 6) -> None:
        self.min_samples = max(2, int(min_samples))

    @staticmethod
    def build_context(snap: dict[str, Any] | None = None, macacz_info: dict[str, Any] | None = None) -> ScanContext:
        s = dict(snap or {})
        m = dict(macacz_info or {})

        raw_mode = str(m.get("access_mode") or s.get("access_mode") or s.get("scan_mode") or "sequential").lower()
        if "rand" in raw_mode or "los" in raw_mode:
            access_mode = "random"
        elif "seq" in raw_mode or "sekw" in raw_mode:
            access_mode = "sequential"
        else:
            access_mode = "unknown"

        raw_op = str(m.get("io_op") or s.get("io_op") or "read").lower()
        io_op = "write" if "write" in raw_op or "zapis" in raw_op else ("read" if "read" in raw_op or "odczyt" in raw_op else "unknown")

        raw_drv = str(m.get("drive_type") or s.get("drive_type") or "").lower()
        if "nvme" in raw_drv:
            drive_type = "nvme"
        elif "ssd" in raw_drv:
            drive_type = "ssd"
        elif "hdd" in raw_drv or "rota" in raw_drv:
            drive_type = "hdd"
        else:
            drive_type = "unknown"

        is_usb = bool(m.get("is_usb") if "is_usb" in m else s.get("is_usb", False))
        lbs = int(m.get("logical_block_size") or s.get("logical_block_size") or 512)
        lbs = lbs if lbs > 0 else 512

        def _opt_int(val: Any) -> int | None:
            if val is None or val == "":
                return None
            try:
                return int(val)
            except (TypeError, ValueError):
                return None

        start_lba = _opt_int(m.get("start_lba") if "start_lba" in m else s.get("start_lba"))
        end_lba = _opt_int(m.get("end_lba") if "end_lba" in m else s.get("end_lba"))
        total_bytes = _opt_int(m.get("total_bytes") if "total_bytes" in m else s.get("total_bytes"))

        if end_lba is None and total_bytes and total_bytes > 0:
            base_lba = start_lba or 0
            end_lba = base_lba + (total_bytes // lbs)

        rot_raw = m.get("rotational") if "rotational" in m else s.get("rotational")
        rotational: int | None = None
        if rot_raw is not None and rot_raw != "":
            try:
                rotational = int(rot_raw)
            except (TypeError, ValueError):
                rotational = None

        conn_str = str(m.get("connection") or s.get("connection") or ("usb" if is_usb else "")).lower()
        if not is_usb and conn_str == "usb":
            is_usb = True

        mac_conf = str(m.get("confidence") or m.get("macacz_confidence") or s.get("macacz_confidence") or "").strip().lower()

        return ScanContext(
            access_mode=access_mode,
            io_op=io_op,
            drive_type=drive_type,
            is_usb=is_usb,
            connection=conn_str,
            rotational=rotational,
            macacz_confidence=mac_conf,
            start_lba=start_lba,
            end_lba=end_lba,
            total_bytes=total_bytes,
            logical_block_size=lbs,
            profile_label=str(s.get("profile_label") or "-"),
        )

    def _locate_lba_range(
        self,
        lbas: list[int | None],
        ctx: ScanContext,
        is_random: bool,
    ) -> DiagnosticLocation:
        valid_lbas = [x for x in lbas if x is not None and x >= 0]
        if not valid_lbas:
            return DiagnosticLocation(
                lba_start=None,
                lba_end=None,
                surface_pct=None,
                is_exact_surface_order=False,
                label="brak LBA w próbkach" if not is_random else "test losowy / brak LBA",
            )

        l_min = min(valid_lbas)
        l_max = max(valid_lbas) + max(1, ctx.logical_block_size // max(1, ctx.logical_block_size))
        pct: float | None = None
        if ctx.start_lba is not None and ctx.end_lba is not None and ctx.end_lba > ctx.start_lba:
            span = float(ctx.end_lba - ctx.start_lba)
            mid = (min(valid_lbas) + max(valid_lbas)) / 2.0
            pct = round(max(0.0, min(100.0, ((mid - ctx.start_lba) / span) * 100.0)), 1)

        lbl = f"LBA {min(valid_lbas)}..{max(valid_lbas)}" + (f" (~{pct:.1f}% zakresu)" if pct is not None else "")
        return DiagnosticLocation(
            lba_start=min(valid_lbas),
            lba_end=max(valid_lbas),
            surface_pct=pct,
            is_exact_surface_order=not is_random,
            label=lbl,
        )

    @staticmethod
    def _dispersion(vals: list[float]) -> float:
        if len(vals) < 2:
            return 0.0
        mean = sum(vals) / len(vals)
        if mean <= 1e-6:
            return 0.0
        return (sum(abs(v - mean) for v in vals) / len(vals)) / mean

    def analyze(
        self,
        samples: list[Any],
        snap: dict[str, Any] | None = None,
        macacz_info: dict[str, Any] | None = None,
    ) -> KATReport:
        ctx = self.build_context(snap=snap, macacz_info=macacz_info)
        is_random = ctx.access_mode == "random"
        is_seq = ctx.access_mode == "sequential"

        limitations: list[str] = []
        if is_random:
            limitations.append("Test losowy: kolejność próbek nie odpowiada kolejności fizycznej na powierzchni.")
        if ctx.start_lba is None or ctx.end_lba is None:
            limitations.append("Brak pełnego zakresu [start_lba, end_lba] — pozycja procentowa na zakresie może być niepełna.")
        if ctx.macacz_confidence == "low":
            limitations.append(
                "Niska pewność rozpoznania urządzenia w macacz.py (confidence=low) — klasyfikacja typu napędu może być niepełna."
            )
        if ctx.drive_type == "ssd" and ctx.is_usb and ctx.rotational == 1:
            limitations.append(
                "Mostek USB zgłasza rotational=1 dla nośnika rozpoznanego jako SSD — zachowanie kolejki i transferu może odzwierciedlać mostek USB-SATA."
            )

        # --- WARSTWA 1: Analiza pomiarów ---
        parsed: list[dict[str, Any]] = []
        for i, s in enumerate(samples or []):
            idx = int(getattr(s, "index", i) if getattr(s, "index", None) is not None else i)
            raw_lba = getattr(s, "lba", None)
            lba_val: int | None = None
            if raw_lba is not None:
                try:
                    lba_val = int(raw_lba)
                except (TypeError, ValueError):
                    lba_val = None
            spd = max(0.0, float(getattr(s, "throughput_mbs", 0.0) or 0.0))
            lat = max(0.0, float(getattr(s, "latency_ms", 0.0) or 0.0))
            status = str(getattr(s, "status", "OK") or "OK").upper()
            parsed.append({"pos": i, "index": idx, "lba": lba_val, "speed": spd, "latency": lat, "status": status})

        unc_rows = [r for r in parsed if r["status"] == "UNC"]
        ok_speeds = [r["speed"] for r in parsed if r["status"] != "UNC" and r["speed"] > 0.05]
        ok_lats = [r["latency"] for r in parsed if r["status"] != "UNC" and r["latency"] > 0.0]

        n_total = len(parsed)
        n_ok = len(ok_speeds)
        avg_spd = (sum(ok_speeds) / n_ok) if n_ok else 0.0
        med_spd = sorted(ok_speeds)[n_ok // 2] if n_ok else 0.0
        avg_lat = (sum(ok_lats) / len(ok_lats)) if ok_lats else 0.0
        disp_spd = self._dispersion(ok_speeds)

        layer1 = {
            "total_samples": n_total,
            "valid_speed_samples": n_ok,
            "unc_count": len(unc_rows),
            "avg_speed_mbs": round(avg_spd, 1),
            "median_speed_mbs": round(med_spd, 1),
            "avg_latency_ms": round(avg_lat, 2),
            "speed_dispersion": round(disp_spd, 3),
        }

        if n_ok < self.min_samples and not unc_rows:
            loc = self._locate_lba_range([r["lba"] for r in parsed], ctx, is_random)
            finding = DiagnosticFinding(
                classification="insufficient_data",
                category="undetermined",
                severity="none",
                confidence=0.95,
                location=loc,
                evidence={"valid_speed_samples": n_ok, "min_samples": self.min_samples},
                limitations=limitations + ["Za mało próbek do wiarygodnej klasyfikacji wzorca transferu."],
                rationale_pl="Zebrano zbyt mało próbek, aby formułować wnioski o charakterystyce lub anomaliach transferu.",
                rationale_en="Too few samples collected to classify transfer characteristics or anomalies reliably.",
                next_step_pl="Kontynuuj skanowanie lub zwiększ liczbę próbek przed wyciąganiem wniosków.",
                next_step_en="Continue scanning or collect more samples before drawing conclusions.",
            )
            return KATReport(
                context=asdict(ctx),
                layer1_measurements=layer1,
                layer2_characteristics={"pattern": "insufficient_data"},
                layer3_diagnostics=[finding],
                primary_classification="insufficient_data",
                confidence=0.95,
                limitations=finding.limitations,
            )

        # --- WARSTWA 2: Klasyfikacja charakterystyki ---
        pattern = "inconclusive"
        char_confidence = 0.45
        char_evidence: dict[str, Any] = {}

        if is_seq and n_ok >= 8:
            head_k = max(2, min(n_ok // 5, int(round(n_ok * 0.15))))
            head = ok_speeds[:head_k]
            tail = ok_speeds[head_k:]
            head_avg = sum(head) / len(head)
            tail_avg = sum(tail) / len(tail)
            tail_disp = self._dispersion(tail)

            if len(tail) >= max(5, int(0.4 * n_ok)) and head_avg >= tail_avg * 1.45 and (head_avg - tail_avg) >= 40.0 and tail_disp <= 0.20:
                pattern = "buffer_drop"
                char_confidence = 0.82 if (ctx.io_op == "write" or ctx.drive_type == "ssd") else 0.68
                char_evidence = {
                    "head_avg_mbs": round(head_avg, 1),
                    "tail_avg_mbs": round(tail_avg, 1),
                    "tail_dispersion": round(tail_disp, 3),
                    "io_op": ctx.io_op,
                    "drive_type": ctx.drive_type,
                }
            else:
                t_len = max(2, n_ok // 3)
                first_avg = sum(ok_speeds[:t_len]) / t_len
                last_avg = sum(ok_speeds[-t_len:]) / t_len
                if first_avg > 0 and last_avg < first_avg * 0.72 and disp_spd < 0.25:
                    pattern = "gradual_slope"
                    char_confidence = 0.78 if ctx.drive_type == "hdd" else 0.65
                    char_evidence = {"first_third_avg_mbs": round(first_avg, 1), "last_third_avg_mbs": round(last_avg, 1)}
        elif n_ok >= 6 and disp_spd < 0.08 and max(ok_speeds) <= 50.0 and (ctx.is_usb or avg_spd <= 45.0):
            pattern = "bus_cap"
            char_confidence = 0.76 if ctx.is_usb else 0.58
            char_evidence = {"avg_speed_mbs": round(avg_spd, 1), "is_usb": ctx.is_usb, "dispersion": round(disp_spd, 3)}
        elif n_ok >= 6:
            jumps = [
                abs(ok_speeds[i] - ok_speeds[i - 1]) / max(1.0, max(ok_speeds[i], ok_speeds[i - 1]))
                for i in range(1, n_ok)
            ]
            unstable_ratio = sum(1 for j in jumps if j > 0.35) / max(1, len(jumps))
            if unstable_ratio >= 0.28 and pattern == "inconclusive":
                pattern = "sawtooth_unstable"
                char_confidence = 0.64
                char_evidence = {"unstable_step_ratio": round(unstable_ratio, 2)}

        # --- WARSTWA 3: Wnioski diagnostyczne ---
        findings: list[DiagnosticFinding] = []
        full_loc = self._locate_lba_range([r["lba"] for r in parsed], ctx, is_random)

        if pattern == "buffer_drop":
            is_write_ssd = ctx.io_op == "write" and ctx.drive_type in ("ssd", "nvme")
            findings.append(
                DiagnosticFinding(
                    classification="buffer_drop",
                    category="characteristic",
                    severity="info",
                    confidence=char_confidence,
                    location=full_loc,
                    evidence=char_evidence,
                    limitations=limitations,
                    rationale_pl=(
                        "Początkowo wysoki transfer z późniejszym wyrównanym spadkiem odpowiada charakterystyce bufora/kontrolera"
                        + (" (szczególnie typowej przy zapisie SSD/buforze SLC)." if is_write_ssd else ".")
                    ),
                    rationale_en=(
                        "Initially high throughput followed by a steady lower plateau matches buffer/controller behavior"
                        + (" (especially typical during SSD writes / SLC caching)." if is_write_ssd else ".")
                    ),
                    next_step_pl="Sprawdź stabilność na dalszym odcinku oraz temperaturę i parametry S.M.A.R.T., jeśli zależy Ci na pełnym obrazie.",
                    next_step_en="Check stability across the remaining span along with temperature and S.M.A.R.T. telemetry.",
                )
            )
        elif pattern == "gradual_slope":
            findings.append(
                DiagnosticFinding(
                    classification="gradual_slope",
                    category="characteristic",
                    severity="info",
                    confidence=char_confidence,
                    location=full_loc,
                    evidence=char_evidence,
                    limitations=limitations,
                    rationale_pl="Stopniowy spadek prędkości wzdłuż zakresu jest zgodny z naturalną charakterystyką stref/ścieżek lub zmiennością nośnika.",
                    rationale_en="Gradual throughput decline across the span aligns with zone/track geometry or media characteristics.",
                    next_step_pl="Porównaj przebieg z poprzednimi pomiarami tego samego urządzenia, aby ocenić, czy profil jest stabilny.",
                    next_step_en="Compare against prior runs on the same device to verify whether the profile is consistent.",
                )
            )
        elif pattern == "bus_cap":
            findings.append(
                DiagnosticFinding(
                    classification="bus_cap",
                    category="characteristic",
                    severity="info",
                    confidence=char_confidence,
                    location=full_loc,
                    evidence=char_evidence,
                    limitations=limitations,
                    rationale_pl="Prędkość jest niska, ale wyrównana — może to wynikać z limitu magistrali, trybu połączenia (np. USB) lub mostka.",
                    rationale_en="Throughput is low yet steady — this may reflect a bus, connection mode (e.g. USB), or bridge ceiling.",
                    next_step_pl="Sprawdź prędkość portu/mostka oraz komunikaty systemowe połączenia przed oceną samego nośnika.",
                    next_step_en="Verify port/bridge speed and connection logs before attributing limits to the drive itself.",
                )
            )
        elif pattern == "sawtooth_unstable":
            findings.append(
                DiagnosticFinding(
                    classification="sawtooth_unstable",
                    category="anomaly",
                    severity="warning",
                    confidence=char_confidence,
                    location=full_loc,
                    evidence=char_evidence,
                    limitations=limitations,
                    rationale_pl="Występują częste skoki transferu między sąsiednimi próbkami bez wyraźnego plateau.",
                    rationale_en="Frequent throughput swings between adjacent samples occur without a steady plateau.",
                    next_step_pl="Sprawdź obciążenie tła, oszczędzanie energii/throttling oraz powtórz test w spokojnych warunkach.",
                    next_step_en="Check background I/O, power/thermal throttling, and re-run under quiet conditions.",
                )
            )

        # Powtarzalne spadki z wyraźnym wzrostem opóźnień (nie mylimy samej niskiej prędkości z błędem)
        slow_lat_rows = [
            r for r in parsed
            if r["status"] != "UNC" and r["speed"] > 0.05 and avg_spd > 0 and r["speed"] < avg_spd * 0.55 and r["latency"] > max(25.0, avg_lat * 2.5)
        ]
        if len(slow_lat_rows) >= 2 and pattern != "bus_cap":
            loc_dip = self._locate_lba_range([r["lba"] for r in slow_lat_rows], ctx, is_random)
            findings.append(
                DiagnosticFinding(
                    classification="local_dips",
                    category="anomaly",
                    severity="warning",
                    confidence=0.72 if not is_random else 0.52,
                    location=loc_dip,
                    evidence={"affected_samples": len(slow_lat_rows), "avg_latency_ms": round(avg_lat, 2)},
                    limitations=limitations,
                    rationale_pl="Wykryto powtarzalne spadki prędkości połączone z wyraźnie wyższym czasem dostępu.",
                    rationale_en="Detected repeatable throughput drops accompanied by elevated access latency.",
                    next_step_pl="Wykonaj ponowny odczyt wskazanego zakresu LBA oraz sprawdź logi jądra i S.M.A.R.T.",
                    next_step_en="Re-read the indicated LBA range and inspect kernel logs and S.M.A.R.T. attributes.",
                )
            )

        if unc_rows:
            loc_unc = self._locate_lba_range([r["lba"] for r in unc_rows], ctx, is_random)
            findings.append(
                DiagnosticFinding(
                    classification="unc_error",
                    category="anomaly",
                    severity="critical",
                    confidence=0.95,
                    location=loc_unc,
                    evidence={"unc_count": len(unc_rows)},
                    limitations=limitations,
                    rationale_pl="Wystąpiły błędy odczytu UNC w trakcie skanowania.",
                    rationale_en="UNC read errors occurred during the scan.",
                    next_step_pl="Zabezpiecz ważne dane, sprawdź stan S.M.A.R.T. oraz wykonaj weryfikację wskazanego zakresu LBA.",
                    next_step_en="Back up important data, check S.M.A.R.T. health, and verify the reported LBA range.",
                )
            )

        if not findings:
            findings.append(
                DiagnosticFinding(
                    classification="inconclusive",
                    category="undetermined",
                    severity="none",
                    confidence=0.5,
                    location=full_loc,
                    evidence={"valid_speed_samples": n_ok, "dispersion": round(disp_spd, 3)},
                    limitations=limitations + ["Brak jednoznacznego wzorca bufora, limitu magistrali ani powtarzalnych anomalii."],
                    rationale_pl="Przebieg nie daje jednoznacznych podstaw do zakwalifikowania ani jako wyraźny efekt bufora, ani jako potwierdzona anomalia.",
                    rationale_en="The profile does not clearly confirm either a buffer effect or a confirmed anomaly.",
                    next_step_pl="Zbierz pełniejszy przebieg lub porównaj z innym trybem/rozmiarem bloku, aby zawęzić interpretację.",
                    next_step_en="Collect a fuller pass or compare across block sizes/modes to narrow interpretation.",
                )
            )

        severity_rank = {"none": 0, "info": 1, "warning": 2, "critical": 3}
        primary = max(findings, key=lambda f: (severity_rank.get(f.severity, 0), f.confidence))

        return KATReport(
            context=asdict(ctx),
            layer1_measurements=layer1,
            layer2_characteristics={"pattern": pattern, "confidence": round(char_confidence, 2), "evidence": char_evidence},
            layer3_diagnostics=findings,
            primary_classification=primary.classification,
            confidence=primary.confidence,
            limitations=sorted(set(limitations)),
        )


KAT = klasyfikator_anomali_transferu


def run_kat_analysis(
    samples: list[Any],
    snap: dict[str, Any] | None = None,
    macacz_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return klasyfikator_anomali_transferu().analyze(samples, snap=snap, macacz_info=macacz_info).to_dict()
