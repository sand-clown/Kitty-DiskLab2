from dataclasses import dataclass, field
from typing import Literal

HealthStatus = Literal["HEALTHY", "WARNING", "CRITICAL", "UNKNOWN"]
CellStatus = Literal["OK", "SLOW", "UNC"]


@dataclass
class DiskTileData:
    path: str
    model: str
    bus: str
    size_gb: float
    temp_c: int | None = None
    health_status: HealthStatus = "UNKNOWN"
    health_score: int = 0
    mounted_info: str = ""


@dataclass
class SmartAttributeRow:
    key: str
    name: str
    value: str
    normalized: str = "—"
    flag: str = "OK"
    description: str = ""


@dataclass
class SmartReportData:
    device_path: str
    model: str = ""
    serial: str = ""
    firmware: str = ""
    protocol: str = ""
    sector_info: str = ""
    temp_limits: str = ""
    self_test_info: str = ""
    status: HealthStatus = "UNKNOWN"
    score: int = 0
    reasons: list[str] = field(default_factory=list)
    metrics: dict[str, str] = field(default_factory=dict)
    error_log_entries: list[str] = field(default_factory=list)
    attributes: list[SmartAttributeRow] = field(default_factory=list)


@dataclass
class ScanSample:
    index: int
    lba: int
    latency_ms: float
    throughput_mbs: float
    status: CellStatus = "OK"
