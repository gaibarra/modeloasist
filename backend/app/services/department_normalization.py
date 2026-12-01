"""Helpers to canonicalize department names and preserve import aliases."""
from __future__ import annotations

from dataclasses import dataclass
import re
import logging

CANONICAL_CAMPUSES = ("Merida", "Montejo", "Chetumal", "Valladolid")
_LONG_DEPARTMENT_PATTERN = re.compile(
    r"^escuela\s+modelo\s*[-/]\s*(merida|m[eé]rida|montejo|chetumal|valladolid)\s*[-/]\s*(.+?)\s*$",
    re.IGNORECASE,
)
_GENERIC_PREFIX_PATTERN = re.compile(r"^escuela\s+modelo\s*[-/]\s*(.+?)\s*$", re.IGNORECASE)
_SHORT_CAMPUS_PATTERN = re.compile(r"^(MTJ|CME|CVA|CCH)(?:\s*[-_/–—]\s*|\s+)(?=\S)", re.IGNORECASE)
_PREFIX_CAMPUSES = {"MTJ": "Montejo", "CME": "Mérida", "CVA": "Valladolid", "CCH": "Chetumal"}


def campus_from_prefix(value: str) -> str | None:
    match = _SHORT_CAMPUS_PATTERN.match(value.strip())
    return _PREFIX_CAMPUSES[match.group(1).upper()] if match else None


def fill_missing_campus(record, candidate: str | None) -> bool:
    """Fill unknown campuses only; keep established values and report conflicts."""
    if not candidate:
        return False
    existing = (record.campus or "").strip()
    if not existing:
        record.campus = candidate
        return True
    normalized = lambda value: value.casefold().replace("é", "e")
    if normalized(existing) != normalized(candidate):
        logging.getLogger(__name__).warning(
            "Conflicto de sede en %s id=%s: se conserva %s; propuesta %s requiere revisión",
            type(record).__name__, getattr(record, "id", None), existing, candidate,
        )
    return False


_CAMPUS_DISPLAY_NAMES = {
    "merida": "Mérida",
    "mérida": "Mérida",
    "montejo": "Montejo",
    "chetumal": "Chetumal",
    "valladolid": "Valladolid",
}


@dataclass(frozen=True)
class CanonicalDepartment:
    raw_name: str
    canonical_name: str
    campus: str | None

    @property
    def aliases(self) -> tuple[str, ...]:
        if not self.raw_name:
            return ()
        if self.raw_name == self.canonical_name:
            return (self.raw_name,)
        return (self.raw_name, self.canonical_name)


def canonicalize_department(value: str | None) -> CanonicalDepartment:
    raw_name = (value or "").strip()
    if not raw_name:
        return CanonicalDepartment(raw_name="", canonical_name="", campus=None)

    match = _LONG_DEPARTMENT_PATTERN.match(raw_name)
    if match:
        campus = _CAMPUS_DISPLAY_NAMES.get(match.group(1).strip().lower())
        canonical_name = match.group(2).strip()
        return CanonicalDepartment(raw_name=raw_name, canonical_name=canonical_name, campus=campus)

    generic_match = _GENERIC_PREFIX_PATTERN.match(raw_name)
    if generic_match:
        canonical_name = generic_match.group(1).strip()
        return CanonicalDepartment(raw_name=raw_name, canonical_name=canonical_name, campus=campus_from_prefix(canonical_name))

    return CanonicalDepartment(raw_name=raw_name, canonical_name=raw_name, campus=campus_from_prefix(raw_name))


def derive_department_campus(value: str | None) -> str | None:
    canonical = canonicalize_department(value)
    if canonical.campus:
        return canonical.campus
    raw_name = canonical.raw_name
    if not raw_name:
        return None
    parts = [part.strip() for part in raw_name.split("/") if part.strip()]
    if len(parts) >= 2:
        candidate = parts[1]
        if candidate in {"Mérida", "Montejo", "Chetumal", "Valladolid"}:
            return candidate
    return None
