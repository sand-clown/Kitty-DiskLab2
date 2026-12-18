#!/usr/bin/env python3
"""Read-only reader for USB-SATA Controller Profile Bundle format 1.0.0.

This module validates an exported profile ZIP and exposes controller- and
attached-device-scoped evidence to applications such as Kitty-DiskLab2.
It never accesses block devices and never executes hardware commands.

Python: 3.10+
Dependencies: standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
import sys
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Iterable

READER_VERSION = "1.0.1"
FORMAT_ID = "org.kitty-disklab.usb-sata-controller-profile-bundle"
SUPPORTED_FORMAT_VERSIONS = {"1.0.0"}
MAX_ARCHIVE_ENTRIES = 256
MAX_TOTAL_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_PROFILE_BYTES = 25 * 1024 * 1024
MAX_MANIFEST_BYTES = 2 * 1024 * 1024


class ProfileBundleError(Exception):
    """Base exception for profile bundle errors."""


class BundleValidationError(ProfileBundleError):
    """Raised when a bundle is unsafe, malformed, or fails integrity checks."""


class ControllerNotFoundError(ProfileBundleError):
    """No controller profile matched the supplied portable USB identity."""


class AmbiguousControllerError(ProfileBundleError):
    """More than one controller profile matched the supplied identity."""


class DeviceCombinationNotFoundError(ProfileBundleError):
    """No attached-device combination matched the supplied identity."""


def _json_no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise BundleValidationError(f"Powtórzony klucz JSON: {key!r}")
        result[key] = value
    return result


def _decode_json(raw: bytes, label: str) -> dict[str, Any]:
    try:
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_json_no_duplicate_keys)
    except BundleValidationError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BundleValidationError(f"Nieprawidłowy JSON ({label}): {exc}") from exc
    if not isinstance(value, dict):
        raise BundleValidationError(f"Korzeń JSON musi być obiektem: {label}")
    return value


def _normalise_hex(value: str | int | None, field: str) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower().removeprefix("0x")
    if not re.fullmatch(r"[0-9a-f]{1,4}", text):
        raise ValueError(f"Nieprawidłowe {field}: {value!r}; oczekiwano maks. 4 cyfr hex.")
    return text.zfill(4)


def _safe_zip_member(name: str) -> bool:
    if not name or "\\" in name or name.startswith("/"):
        return False
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        return False
    return True


def _identity_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _walk_text_values(value: Any) -> Iterable[str]:
    """Yield strings nested in JSON-like structures."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _walk_text_values(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_text_values(child)


def _ata_media_type_from_observation(obs: dict[str, Any]) -> tuple[str | None, list[dict[str, str]]]:
    """Infer HDD/SSD only from explicit ATA-reported rotation-rate text/evidence."""
    found: list[dict[str, str]] = []
    tests = obs.get("tests") or {}

    smart = tests.get("ata_smart_info") if isinstance(tests, dict) else None
    smart_text = "\n".join(_walk_text_values(smart or {}))
    hdparm = tests.get("hdparm_ata_identify") if isinstance(tests, dict) else None
    hdparm_text = "\n".join(_walk_text_values(hdparm or {}))

    explicit_patterns = (
        ("SSD", re.compile(r"(?:Rotation Rate|Nominal Media Rotation Rate):\s*Solid State Device", re.I), "ATA_REPORTED_SOLID_STATE"),
        ("HDD", re.compile(r"(?:Rotation Rate|Nominal Media Rotation Rate):\s*(?:[0-9]+\s*rpm|[0-9]+\s*RPM)", re.I), "ATA_REPORTED_ROTATIONAL_MEDIA"),
    )
    for media_type, pattern, source in explicit_patterns:
        if pattern.search(smart_text):
            found.append({"media_type": media_type, "source": "smartctl_ata_identify", "evidence": source})
        if pattern.search(hdparm_text):
            found.append({"media_type": media_type, "source": "hdparm_ata_identify", "evidence": source})

    # Newer observations may include structured ATA-based classification.
    detection = obs.get("drive_type_detection")
    if isinstance(detection, dict) and detection.get("status") == "ATA_REPORTED":
        detected = str(obs.get("drive_type_effective") or obs.get("drive_type_auto") or "").upper()
        if detected in {"HDD", "SSD"}:
            found.append({"media_type": detected, "source": "structured_ata_detection", "evidence": "ATA_REPORTED"})

    types = {item["media_type"] for item in found}
    if len(types) == 1:
        return next(iter(types)), found
    if len(types) > 1:
        return "CONFLICTING", found
    return None, found


@dataclass(frozen=True)
class DeviceCombination:
    """A summary for one exact controller + attached-device combination."""

    profile: "ControllerProfile"
    data: dict[str, Any]

    @property
    def fingerprint(self) -> str | None:
        return self.data.get("device_fingerprint")

    @property
    def identity(self) -> dict[str, Any]:
        return dict(self.data.get("device_identity") or {})

    @property
    def media_type(self) -> str | None:
        assessment = self.media_type_assessment()
        inferred = assessment.get("effective_media_type")
        if inferred in {"HDD", "SSD", "CONFLICTING"}:
            return str(inferred)
        value = self.data.get("media_type")
        return str(value) if value is not None else None

    @property
    def media_type_provenance(self) -> dict[str, Any]:
        original = dict(self.data.get("media_type_provenance") or {})
        assessment = self.media_type_assessment()
        if assessment.get("ata_evidence"):
            original = dict(original)
            original["ATA_REPORTED_FROM_STORED_OUTPUT"] = sorted({
                item["media_type"] for item in assessment["ata_evidence"]
            })
        return original

    def media_type_assessment(self) -> dict[str, Any]:
        """Return media type with provenance; raw profile data is never modified."""
        evidence: list[dict[str, str]] = []
        observations = self.source_observations()
        inferred_types: set[str] = set()
        for obs in observations:
            media_type, items = _ata_media_type_from_observation(obs)
            evidence.extend(items)
            if media_type in {"HDD", "SSD"}:
                inferred_types.add(media_type)
            elif media_type == "CONFLICTING":
                inferred_types.update(item["media_type"] for item in items)
        if len(inferred_types) > 1:
            effective = "CONFLICTING"
            source_status = "CONFLICTING_ATA_EVIDENCE"
        elif len(inferred_types) == 1:
            effective = next(iter(inferred_types))
            source_status = "ATA_REPORTED_FROM_STORED_OUTPUT"
        else:
            effective = self.data.get("media_type")
            source_status = "PROFILE_SUMMARY_OR_LEGACY_CONFIRMATION"
        return {
            "effective_media_type": effective,
            "source_status": source_status,
            "ata_evidence": evidence,
            "profile_summary_media_type": self.data.get("media_type"),
            "profile_summary_provenance": dict(self.data.get("media_type_provenance") or {}),
        }

    @property
    def observation_count(self) -> int:
        return int(self.data.get("observation_count") or 0)

    @property
    def tests(self) -> dict[str, Any]:
        return dict(self.data.get("tests") or {})

    def test_result(self, test_name: str) -> dict[str, Any] | None:
        """Return the stored aggregate verbatim; do not coerce it to bool."""
        value = self.tests.get(test_name)
        return dict(value) if isinstance(value, dict) else None

    def test_metadata(self, test_name: str) -> dict[str, Any]:
        """Resolve test metadata from its exact source observations.

        Aggregate status and metadata provenance remain separate. The basis
        prefers the latest attempted observation, while the latest observation
        note remains available to explain a later read-only/non-attempt result.
        No raw profile data is modified.
        """
        raw = self.test_result(test_name) or {}
        observations = self.source_observations(test_name)
        refs = self.evidence_sessions(test_name)

        by_session = {
            str(obs.get("session_id")): obs
            for obs in observations
            if obs.get("session_id")
        }

        latest_observed_id = (
            raw.get("latest_observed_session_id")
            or raw.get("latest_session_id")
        )
        latest_attempted_id = raw.get("latest_attempted_session_id")

        if not latest_attempted_id:
            attempted_refs = [
                ref for ref in refs
                if ref.get("attempted") is True and ref.get("session_id")
            ]
            if attempted_refs:
                latest_attempted_id = attempted_refs[-1].get("session_id")

        def test_payload(observation: dict[str, Any] | None) -> dict[str, Any]:
            if not isinstance(observation, dict):
                return {}
            tests = observation.get("tests")
            value = tests.get(test_name) if isinstance(tests, dict) else None
            return value if isinstance(value, dict) else {}

        latest_observation = (
            by_session.get(str(latest_observed_id))
            if latest_observed_id is not None else None
        )
        latest_attempt = (
            by_session.get(str(latest_attempted_id))
            if latest_attempted_id is not None else None
        )

        entries = [
            (obs, test_payload(obs))
            for obs in observations
            if test_payload(obs)
        ]

        if latest_observation is None and entries:
            latest_observation = entries[-1][0]
        if latest_attempt is None and latest_attempted_id is not None:
            latest_attempt = by_session.get(str(latest_attempted_id))

        latest_entry = test_payload(latest_observation)
        attempt_entry = test_payload(latest_attempt)

        def first_value(field: str, preferred: list[dict[str, Any]]) -> Any:
            for entry in preferred:
                value = entry.get(field)
                if value not in (None, ""):
                    return value
            for _, entry in reversed(entries):
                value = entry.get(field)
                if value not in (None, ""):
                    return value
            return None

        # Scope describes the newest available observation.
        scope = first_value("scope", [latest_entry, raw, attempt_entry])

        # Basis should explain the evidence supporting an attempted result.
        # When no attempt exists, use the latest observation's basis.
        basis = first_value("basis", [attempt_entry, raw, latest_entry])

        # A newer read-only observation may contain an important limitation
        # even when an older functional attempt remains in the aggregate.
        note = first_value("note", [latest_entry, raw, attempt_entry])

        return {
            "scope": scope,
            "basis": basis,
            "source_note": note,
            "latest_observation_basis": latest_entry.get("basis"),
            "latest_observation_note": latest_entry.get("note"),
            "latest_attempt_basis": attempt_entry.get("basis"),
            "latest_attempt_note": attempt_entry.get("note"),
            "latest_observation_session_id": (
                latest_observed_id
                or (latest_observation or {}).get("session_id")
            ),
            "latest_attempted_session_id": (
                latest_attempted_id
                or (latest_attempt or {}).get("session_id")
            ),
        }

    def test_assessment(self, test_name: str) -> dict[str, Any]:
        """Expose raw aggregate and semantic comparability as separate fields."""
        raw = self.test_result(test_name)
        if raw is None:
            return {
                "test_name": test_name,
                "raw_aggregate_status": "UNKNOWN",
                "assessment_status": "UNKNOWN",
                "latest_observation_status": None,
                "evidence_comparability": "NO_EVIDENCE",
                "requires_manual_review": False,
            }

        aggregate = raw.get("aggregate_status", raw.get("status", "UNKNOWN"))
        latest = raw.get("latest_observed_status", raw.get("latest_status"))
        refs = [r for r in (raw.get("evidence_refs") or []) if isinstance(r, dict)]
        versions = {str(r.get("tester_version")) for r in refs if r.get("tester_version")}
        session_ids = {r.get("session_id") for r in refs if r.get("session_id")}
        observations = [o for o in self.profile.observations if o.get("session_id") in session_ids]
        rules = {o.get("interpretation_rules_version") for o in observations}
        missing_rules = not observations or any(v in (None, "") for v in rules)
        version_mixed = len(versions) > 1 or any(not r.get("tester_version") for r in refs)
        rules_mixed = len(rules) > 1

        if aggregate == "MIXED_EVIDENCE" and (version_mixed or missing_rules or rules_mixed):
            assessment = "SEMANTICS_UNVERIFIED"
            comparability = "NOT_ESTABLISHED_ACROSS_HISTORICAL_VERSIONS"
            review = True
            note = (
                "Wyniki historyczne mają różne lub niekompletne metadane wersji/reguł. "
                "Nie wolno interpretować MIXED_EVIDENCE jako konfliktu sprzętowego. "
                "Najnowszą obserwację pokazano osobno."
            )
        elif aggregate == "MIXED_EVIDENCE":
            assessment = "MIXED_EVIDENCE"
            comparability = "COMPARABLE_EVIDENCE_DISAGREEMENT"
            review = True
            note = "Porównywalne próby dały różne wyniki; wymagana analiza konfliktu."
        else:
            assessment = str(aggregate)
            comparability = "NOT_APPLICABLE" if len(refs) < 2 else "NO_CONTRADICTION_IN_AGGREGATE"
            review = assessment in {"INCONSISTENT", "INCONCLUSIVE", "INCOMPLETE"}
            note = None

        metadata = self.test_metadata(test_name)

        return {
            "test_name": test_name,
            "raw_aggregate_status": aggregate,
            "assessment_status": assessment,
            "latest_observation_status": latest,
            "latest_session_id": raw.get("latest_observed_session_id") or raw.get("latest_session_id"),
            "latest_observed_at_utc": raw.get("latest_observed_at_utc") or raw.get("latest_observed_at_utc"),
            "evidence_comparability": comparability,
            "tester_versions": sorted(versions),
            "interpretation_rules_versions": sorted(str(v) for v in rules if v not in (None, "")),
            "requires_manual_review": review,
            "scope": metadata.get("scope"),
            "basis": metadata.get("basis"),
            "source_note": metadata.get("source_note"),
            "latest_observation_basis": metadata.get("latest_observation_basis"),
            "latest_observation_note": metadata.get("latest_observation_note"),
            "latest_attempt_basis": metadata.get("latest_attempt_basis"),
            "latest_attempt_note": metadata.get("latest_attempt_note"),
            "latest_observation_session_id": metadata.get("latest_observation_session_id"),
            "latest_attempted_session_id": metadata.get("latest_attempted_session_id"),
            "note": note,
        }

    def evidence_sessions(self, test_name: str) -> list[dict[str, Any]]:
        result = self.test_result(test_name) or {}
        refs = result.get("evidence_refs") or []
        return [dict(item) for item in refs if isinstance(item, dict)]

    def source_observations(self, test_name: str | None = None) -> list[dict[str, Any]]:
        """Resolve session references to the original observations, if present."""
        if test_name:
            session_ids = {
                item.get("session_id") for item in self.evidence_sessions(test_name)
                if item.get("session_id")
            }
        else:
            session_ids = {
                obs.get("session_id") for obs in self.profile.observations
                if obs.get("device_fingerprint") == self.fingerprint
                and obs.get("session_id")
            }
        return [
            dict(obs) for obs in self.profile.observations
            if obs.get("session_id") in session_ids
        ]

    def recommendations(self) -> list[dict[str, Any]]:
        summary = self.profile.summary
        items = summary.get("recommended_next_tests") or []
        fp = self.fingerprint
        return [
            dict(item) for item in items
            if isinstance(item, dict)
            and (item.get("device_fingerprint") in (None, fp))
        ]

    def warnings(self) -> list[str]:
        warnings: list[str] = []
        media_assessment = self.media_type_assessment()
        if self.media_type == "CONFLICTING":
            warnings.append("Typ nośnika ma sprzeczne dowody ATA; nie wybieraj automatycznie HDD ani SSD.")
        elif self.media_type is None:
            warnings.append("Typ nośnika nie został ustalony.")
        elif media_assessment.get("source_status") == "PROFILE_SUMMARY_OR_LEGACY_CONFIRMATION":
            provenance_values = {
                source
                for values in self.media_type_provenance.values()
                for source in (values if isinstance(values, list) else [values])
            }
            if provenance_values and provenance_values <= {"LEGACY_OPERATOR_CONFIRMED"}:
                warnings.append("Typ nośnika pochodzi wyłącznie z historycznego potwierdzenia operatora; brak zachowanego tekstowego dowodu ATA.")
        if not self.data.get("device_identity", {}).get("serial"):
            warnings.append("Brak numeru seryjnego nośnika; dopasowanie urządzenia jest mniej precyzyjne.")
        for test_name, result in self.tests.items():
            if not isinstance(result, dict) or result.get("aggregate_status") != "MIXED_EVIDENCE":
                continue
            refs = result.get("evidence_refs") or []
            versions = {r.get("tester_version") for r in refs if isinstance(r, dict) and r.get("tester_version")}
            session_ids = {
                r.get("session_id") for r in refs
                if isinstance(r, dict) and r.get("session_id")
            }
            source_obs = [
                obs for obs in self.profile.observations
                if obs.get("session_id") in session_ids
            ]
            rules_versions = {
                obs.get("interpretation_rules_version")
                for obs in source_obs
            }
            rules_missing = not source_obs or any(value is None for value in rules_versions)
            if len(versions) > 1 or rules_missing or len(rules_versions) > 1 or any(
                not r.get("tester_version") for r in refs if isinstance(r, dict)
            ):
                version_text = ", ".join(sorted(versions)) if versions else "brak danych"
                latest_status = result.get("latest_observed_status", result.get("latest_status", "UNKNOWN"))
                warnings.append(
                    f"{test_name}: surowe MIXED_EVIDENCE ma semantykę historyczną niezweryfikowaną "
                    f"(wersje testera: {version_text}; reguły interpretacji: "
                    f"{'niezapisane lub niepełne' if rules_missing else 'różne'}). "
                    f"Najnowsza obserwacja: {latest_status}. Nie traktuj tego jako potwierdzonego konfliktu sprzętowego."
                )
        return warnings

    def as_dict(self, include_evidence: bool = False) -> dict[str, Any]:
        result = {
            "device_fingerprint": self.fingerprint,
            "device_identity": self.identity,
            "media_type": self.media_type,
            "media_type_provenance": self.media_type_provenance,
            "media_type_assessment": self.media_type_assessment(),
            "media_type_evidence_counts": self.data.get("media_type_evidence_counts", {}),
            "observation_count": self.observation_count,
            "first_observed_at_utc": self.data.get("first_observed_at_utc"),
            "last_observed_at_utc": self.data.get("last_observed_at_utc"),
            "latest_session_id": self.data.get("latest_session_id"),
            "latest_tester_version": self.data.get("latest_tester_version"),
            "tests": self.tests,
            "test_assessments": {
                name: self.test_assessment(name) for name in self.tests
            },
            "recommended_next_tests": self.recommendations(),
            "warnings": self.warnings(),
        }
        if include_evidence:
            result["source_observations"] = self.source_observations()
        return result


@dataclass(frozen=True)
class ControllerProfile:
    """One validated controller profile loaded from the bundle."""

    data: dict[str, Any]
    manifest_entry: dict[str, Any]

    @property
    def key(self) -> str:
        return str(self.data.get("profile_key"))

    @property
    def schema_version(self) -> str | None:
        value = self.data.get("schema_version")
        return str(value) if value is not None else None

    @property
    def identity(self) -> dict[str, Any]:
        return dict(self.data.get("controller_identity") or {})

    @property
    def observations(self) -> list[dict[str, Any]]:
        return [x for x in (self.data.get("device_observations") or []) if isinstance(x, dict)]

    @property
    def summary(self) -> dict[str, Any]:
        value = self.data.get("capability_summary") or {}
        return dict(value) if isinstance(value, dict) else {}

    @property
    def controller_level_observations(self) -> dict[str, Any]:
        return dict(self.summary.get("controller_level_observations") or {})

    @property
    def combinations(self) -> list[DeviceCombination]:
        items = self.summary.get("device_combinations") or []
        return [DeviceCombination(self, item) for item in items if isinstance(item, dict)]

    def find_device_combinations(
        self,
        *,
        model: str,
        serial: str | None = None,
        firmware: str | None = None,
    ) -> list[DeviceCombination]:
        """Exact model match; supplied serial/firmware must also match exactly."""
        model_value = _identity_text(model)
        serial_value = _identity_text(serial)
        firmware_value = _identity_text(firmware)
        matches: list[DeviceCombination] = []
        for combo in self.combinations:
            identity = combo.identity
            if _identity_text(identity.get("model")) != model_value:
                continue
            if serial_value is not None and _identity_text(identity.get("serial")) != serial_value:
                continue
            if firmware_value is not None and _identity_text(identity.get("firmware")) != firmware_value:
                continue
            matches.append(combo)
        return matches

    def require_device_combination(
        self,
        *,
        model: str,
        serial: str | None = None,
        firmware: str | None = None,
    ) -> DeviceCombination:
        matches = self.find_device_combinations(model=model, serial=serial, firmware=firmware)
        if not matches:
            raise DeviceCombinationNotFoundError(
                f"Brak kombinacji dla model={model!r}, serial={serial!r}, firmware={firmware!r}."
            )
        if len(matches) > 1:
            raise ProfileBundleError(
                "Dopasowanie nośnika jest niejednoznaczne; podaj numer seryjny i firmware."
            )
        return matches[0]

    def portable_identity(self) -> dict[str, Any]:
        """Return identity fields usable on another host; omit host-local paths."""
        identity = self.identity
        portable_keys = (
            "vid", "pid", "bcd_device", "manufacturer", "product", "serial",
            "ids_database_description",
        )
        return {key: identity.get(key) for key in portable_keys if key in identity}

    def as_dict(self) -> dict[str, Any]:
        return {
            "profile_key": self.key,
            "profile_schema_version": self.schema_version,
            "controller_identity": self.portable_identity(),
            "observed_interface": {
                "drivers": self.summary.get("controller_level_observations", {})
                    .get("usb_transport", {}).get("observed_drivers", []),
                "usb_speeds_mbps": self.summary.get("controller_level_observations", {})
                    .get("usb_transport", {}).get("observed_usb_speeds_mbps", []),
                "note": "Sterownik i szybkość łącza są obserwacjami połączenia, nie gwarancją możliwości ani przepustowości.",
            },
            "coverage": self.summary.get("coverage", {}),
            "controller_level_observations": self.controller_level_observations,
            "device_combinations": [c.as_dict() for c in self.combinations],
            "recommended_next_tests": self.summary.get("recommended_next_tests", []),
            "external_evidence_present": bool(self.data.get("external_evidence")),
        }


class ProfileBundle:
    """Validated, read-only view over a USB-SATA profile bundle ZIP."""

    def __init__(self, path: str, manifest: dict[str, Any], profiles: list[ControllerProfile]):
        self.path = path
        self.manifest = manifest
        self.profiles = profiles

    @classmethod
    def load(cls, path: str) -> "ProfileBundle":
        try:
            archive = zipfile.ZipFile(path, "r")
        except (OSError, zipfile.BadZipFile) as exc:
            raise BundleValidationError(f"Nie można otworzyć pakietu ZIP: {exc}") from exc

        with archive:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                raise BundleValidationError("Pakiet zawiera zbyt wiele elementów ZIP.")
            names: set[str] = set()
            file_names: set[str] = set()
            directory_names: set[str] = set()
            total_size = 0
            for info in infos:
                if info.filename in names:
                    raise BundleValidationError(f"Powtórzony element ZIP: {info.filename}")
                names.add(info.filename)
                if not _safe_zip_member(info.filename):
                    raise BundleValidationError(f"Niebezpieczna ścieżka ZIP: {info.filename!r}")
                if info.flag_bits & 0x1:
                    raise BundleValidationError(f"Szyfrowany element ZIP nie jest obsługiwany: {info.filename}")
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise BundleValidationError(f"Dowiązanie symboliczne w ZIP jest niedozwolone: {info.filename}")
                if info.is_dir():
                    directory_names.add(info.filename)
                else:
                    file_names.add(info.filename)
                    total_size += info.file_size
                    if total_size > MAX_TOTAL_UNCOMPRESSED_BYTES:
                        raise BundleValidationError("Pakiet przekracza limit rozpakowanego rozmiaru.")
            if directory_names - {"profiles/"}:
                raise BundleValidationError("Pakiet zawiera nieoczekiwany katalog ZIP.")

            if "manifest.json" not in names:
                raise BundleValidationError("Brak manifest.json.")
            manifest_info = archive.getinfo("manifest.json")
            if manifest_info.file_size > MAX_MANIFEST_BYTES:
                raise BundleValidationError("manifest.json jest zbyt duży.")
            manifest = _decode_json(archive.read("manifest.json"), "manifest.json")
            if manifest.get("format_id") != FORMAT_ID:
                raise BundleValidationError("Nieznany format_id pakietu.")
            version = str(manifest.get("format_version", ""))
            if version not in SUPPORTED_FORMAT_VERSIONS:
                raise BundleValidationError(f"Nieobsługiwana wersja formatu pakietu: {version!r}")
            declared = manifest.get("profiles")
            if not isinstance(declared, list):
                raise BundleValidationError("manifest.profiles musi być listą.")
            if manifest.get("profile_count") != len(declared):
                raise BundleValidationError("profile_count nie zgadza się z manifest.profiles.")

            expected_members = {"manifest.json"}
            profiles: list[ControllerProfile] = []
            profile_keys: set[str] = set()
            declared_members: set[str] = set()
            for entry in declared:
                if not isinstance(entry, dict):
                    raise BundleValidationError("Nieprawidłowy wpis profilu w manifeście.")
                member = entry.get("member")
                key = entry.get("profile_key")
                if not isinstance(member, str) or not member.startswith("profiles/") or not _safe_zip_member(member):
                    raise BundleValidationError(f"Nieprawidłowa ścieżka profilu w manifeście: {member!r}")
                if member in declared_members:
                    raise BundleValidationError(f"Powtórzony member w manifeście: {member}")
                declared_members.add(member)
                expected_members.add(member)
                if key in profile_keys:
                    raise BundleValidationError(f"Powtórzony profile_key: {key}")
                profile_keys.add(key)
                if member not in names:
                    raise BundleValidationError(f"Brak profilu wskazanego w manifeście: {member}")
                info = archive.getinfo(member)
                if info.file_size > MAX_PROFILE_BYTES:
                    raise BundleValidationError(f"Profil jest zbyt duży: {member}")
                raw = archive.read(member)  # zipfile verifies CRC while reading
                if len(raw) != entry.get("size_bytes"):
                    raise BundleValidationError(f"Niezgodny size_bytes: {member}")
                actual_hash = hashlib.sha256(raw).hexdigest()
                if actual_hash.lower() != str(entry.get("sha256", "")).lower():
                    raise BundleValidationError(f"Niezgodny SHA256: {member}")
                profile_data = _decode_json(raw, member)
                if profile_data.get("profile_type") != "usb_storage_bridge":
                    raise BundleValidationError(f"Nieprawidłowy profile_type: {member}")
                if profile_data.get("profile_key") != key:
                    raise BundleValidationError(f"profile_key nie zgadza się z manifestem: {member}")
                if str(profile_data.get("schema_version")) != str(entry.get("profile_schema_version")):
                    raise BundleValidationError(f"Wersja schematu profilu nie zgadza się z manifestem: {member}")
                identity = profile_data.get("controller_identity")
                if not isinstance(identity, dict) or not identity.get("vid") or not identity.get("pid"):
                    raise BundleValidationError(f"Brak VID/PID w profilu: {member}")
                observations = profile_data.get("device_observations")
                if not isinstance(observations, list):
                    raise BundleValidationError(f"device_observations nie jest listą: {member}")
                session_ids: set[str] = set()
                for obs in observations:
                    if not isinstance(obs, dict):
                        raise BundleValidationError(f"Nieprawidłowa obserwacja w {member}")
                    sid = obs.get("session_id")
                    if sid:
                        if sid in session_ids:
                            raise BundleValidationError(f"Powtórzony session_id {sid} w {member}")
                        session_ids.add(sid)
                if len(observations) != entry.get("observation_count"):
                    raise BundleValidationError(f"observation_count nie zgadza się z manifestem: {member}")
                profile = ControllerProfile(profile_data, dict(entry))
                profiles.append(profile)

            unexpected = file_names - expected_members
            if unexpected:
                raise BundleValidationError(
                    "Pakiet zawiera nieopisane elementy: " + ", ".join(sorted(unexpected))
                )
            return cls(str(path), manifest, profiles)

    def find_controllers(
        self,
        *,
        vid: str | int,
        pid: str | int,
        bcd_device: str | int | None = None,
        usb_serial: str | None = None,
    ) -> list[ControllerProfile]:
        """Match portable USB identity. Never match on usb.ids descriptions or sysfs paths."""
        want_vid = _normalise_hex(vid, "VID")
        want_pid = _normalise_hex(pid, "PID")
        want_bcd = _normalise_hex(bcd_device, "BCD device")
        want_serial = _identity_text(usb_serial)
        matches: list[ControllerProfile] = []
        for profile in self.profiles:
            identity = profile.identity
            try:
                got_vid = _normalise_hex(identity.get("vid"), "profile VID")
                got_pid = _normalise_hex(identity.get("pid"), "profile PID")
                got_bcd = _normalise_hex(identity.get("bcd_device"), "profile BCD")
            except ValueError:
                continue
            if got_vid != want_vid or got_pid != want_pid:
                continue
            if want_bcd is not None and got_bcd != want_bcd:
                continue
            if want_serial is not None and _identity_text(identity.get("serial")) != want_serial:
                continue
            matches.append(profile)
        return matches

    def require_controller(self, **kwargs: Any) -> ControllerProfile:
        matches = self.find_controllers(**kwargs)
        if not matches:
            raise ControllerNotFoundError("Nie znaleziono profilu dla podanej tożsamości USB.")
        if len(matches) > 1:
            raise AmbiguousControllerError(
                "Tożsamość USB pasuje do kilku profili; podaj BCD device i/lub USB serial."
            )
        return matches[0]

    def list_profiles(self) -> list[dict[str, Any]]:
        return [
            {
                "profile_key": p.key,
                "profile_schema_version": p.schema_version,
                "controller_identity": p.portable_identity(),
                "observation_count": len(p.observations),
                "device_combination_count": len(p.combinations),
            }
            for p in self.profiles
        ]

    def query(
        self,
        *,
        vid: str | int,
        pid: str | int,
        bcd_device: str | int | None = None,
        usb_serial: str | None = None,
        model: str | None = None,
        device_serial: str | None = None,
        firmware: str | None = None,
        test_name: str | None = None,
        include_source_observations: bool = False,
    ) -> dict[str, Any]:
        controller = self.require_controller(
            vid=vid, pid=pid, bcd_device=bcd_device, usb_serial=usb_serial
        )
        result: dict[str, Any] = {
            "bundle": {
                "format_id": self.manifest.get("format_id"),
                "format_version": self.manifest.get("format_version"),
                "exported_at_utc": self.manifest.get("exported_at_utc"),
            },
            "controller_profile": controller.as_dict(),
            "match": {
                "vid": _normalise_hex(vid, "VID"),
                "pid": _normalise_hex(pid, "PID"),
                "bcd_device": _normalise_hex(bcd_device, "BCD device"),
                "usb_serial_checked": usb_serial is not None,
                "match_scope": "USB_CONTROLLER_IDENTITY",
                "match_quality": (
                    "EXACT_USB_IDENTITY" if bcd_device is not None and usb_serial is not None
                    else "VID_PID_BCD_MATCH_SERIAL_NOT_CHECKED" if bcd_device is not None
                    else "VID_PID_SERIAL_MATCH_NO_BCD" if usb_serial is not None
                    else "VID_PID_ONLY_POTENTIALLY_AMBIGUOUS"
                ),
                "matched_usb_serial": controller.identity.get("serial"),
            },
            "external_evidence_note": (
                "Ten pakiet nie zawiera sekcji external_evidence. Ręczne wyniki OWC zebrane poza testerem "
                "nie są częścią tego profilu i nie mogą być wywnioskowane przez czytnik."
            ) if not controller.data.get("external_evidence") else None,
        }
        if model is not None:
            combos = controller.find_device_combinations(
                model=model, serial=device_serial, firmware=firmware
            )
            if not combos:
                raise DeviceCombinationNotFoundError(
                    "Mostek został dopasowany, ale pakiet nie zawiera dokładnej kombinacji dla podanego dysku."
                )
            if len(combos) > 1:
                raise ProfileBundleError("Kombinacja dysku jest niejednoznaczna; podaj serial i firmware.")
            combo = combos[0]
            combo_data = combo.as_dict(include_evidence=include_source_observations)
            if test_name:
                combo_data["requested_test"] = {
                    "name": test_name,
                    "result": combo.test_result(test_name),
                    "assessment": combo.test_assessment(test_name),
                    "evidence_sessions": combo.evidence_sessions(test_name),
                }
            result["device_combination"] = combo_data
        elif test_name:
            result["requested_test"] = {
                "name": test_name,
                "scope_note": "Test zależny od nośnika; podaj też --model, aby uzyskać wynik właściwej kombinacji.",
            }
        return result


def _json_dump(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Walidacja i odczyt profili mostków USB-SATA z pakietu ZIP (bez dostępu do urządzeń)."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("validate", "list"):
        item = sub.add_parser(command)
        item.add_argument("--package", required=True, help="Ścieżka do usb_sata_profiles_1_0.zip")
    query = sub.add_parser("query")
    query.add_argument("--package", required=True)
    query.add_argument("--vid", required=True)
    query.add_argument("--pid", required=True)
    query.add_argument("--bcd-device")
    query.add_argument("--usb-serial")
    query.add_argument("--model")
    query.add_argument("--device-serial")
    query.add_argument("--firmware")
    query.add_argument("--test", dest="test_name")
    query.add_argument("--include-source-observations", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        bundle = ProfileBundle.load(args.package)
        if args.command == "validate":
            _json_dump({
                "valid": True,
                "reader_version": READER_VERSION,
                "format_id": bundle.manifest.get("format_id"),
                "format_version": bundle.manifest.get("format_version"),
                "profile_count": len(bundle.profiles),
                "profiles": bundle.list_profiles(),
                "note": "Walidacja pakietu nie oznacza aktualności wszystkich wniosków diagnostycznych.",
            })
        elif args.command == "list":
            _json_dump({"profiles": bundle.list_profiles()})
        elif args.command == "query":
            _json_dump(bundle.query(
                vid=args.vid,
                pid=args.pid,
                bcd_device=args.bcd_device,
                usb_serial=args.usb_serial,
                model=args.model,
                device_serial=args.device_serial,
                firmware=args.firmware,
                test_name=args.test_name,
                include_source_observations=args.include_source_observations,
            ))
        return 0
    except (ProfileBundleError, ValueError, OSError) as exc:
        print(f"BŁĄD: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
