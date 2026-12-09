"""Millimetre actuals and measurement methods (量法) captured in the damage flow.

The historical trial sheet only keeps the *magnitude* of a size gap, but the
physical original and spare garments still have real measurements. This module
holds the append-only millimetre ledger, normalises measurement methods to a
common circumference basis, and derives the signed tight/loose direction that
the old absolute-gap ranking collapsed.
"""
from __future__ import annotations

import re
from typing import Any

from core.errors import DomainError

# Hard size gates kept compatible with the original centimetre thresholds
# (chest 10 cm / height 12 cm), now expressed in millimetres.
CHEST_LIMIT_MM = 100
HEIGHT_LIMIT_MM = 120

# Asymmetric directional scales (mm): a too-small garment is worse than an
# equally large too-loose one, so tightness decays the confidence faster.
CHEST_TIGHT_SCALE_MM = 45.0
CHEST_LOOSE_SCALE_MM = 90.0
HEIGHT_TIGHT_SCALE_MM = 70.0
HEIGHT_LOOSE_SCALE_MM = 140.0

_DIRECTIONS = ("tight", "loose", "exact")

_OUTFIT_KEYS = (
    "outfit", "outfit_code", "outfitCode", "garment", "garment_code",
    "costume", "costume_code", "stock_code", "sku",
    "outfit_ref", "spare", "spare_outfit",
    "outfit编号", "备服", "备服编号", "备用戏服", "物资编号", "服装编号", "件号", "戏服编号",
)
_CHEST_KEYS = (
    "chest_mm", "chest_millimeters", "chest_mm_value", "chest_measure_mm",
    "chest_circumference_mm", "bust_mm", "chest", "bust",
    "chest_cm", "chest_centimeters",
    "胸围_mm", "胸围毫米", "实测胸围", "胸围", "胸围",
)
_HEIGHT_KEYS = (
    "height_mm", "height_millimeters", "height_mm_value", "height_measure_mm",
    "garment_length_mm", "length_mm", "coat_length_mm", "height", "length",
    "height_cm", "height_centimeters",
    "衣长_mm", "衣长毫米", "实测衣长", "衣长", "身长", "身高", "长度",
)
_METHOD_KEYS = (
    "method", "measure_method", "measurement_method", "measurementMethod",
    "measure_method_code", "measurement_method_code", "method_code",
    "measure", "measurement",
    "量法", "测量方法", "量法说明", "测量方式", "量法名称",
)
_NOTE_KEYS = ("note", "method_note", "measurement_note", "memo", "remark", "remarks", "备注", "说明")
_REASON_KEYS = (
    "correction_reason", "reason", "correction_note", "correction_reason_text",
    "更正原因", "更正说明", "修正原因", "修正说明",
)
_RECORD_LIST_KEYS = ("records", "items", "measurements", "entries", "rows", "list", "data", "samples")

_HALF_CHEST_MARKERS = ("半围", "half", "flat-half", "flathalf", "half-chest", "half_chest", "halfcirc")
_CM_UNIT = ("cm", "厘米", "公分")
_MM_UNIT = ("mm", "毫米", "公厘")
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _first_present(raw: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in raw and raw[key] is not None:
            return raw[key]
    # Case-insensitive / alias fallback for arbitrary clients.
    lowered = {str(k).strip().lower(): v for k, v in raw.items()}
    for key in keys:
        if key.lower() in lowered and lowered[key.lower()] is not None:
            return lowered[key.lower()]
    return None


def coerce_mm(value: Any, *, explicit_unit: str | None = None) -> int:
    """Coerce a measurement to millimetres, accepting numbers and labelled strings."""
    if isinstance(value, bool):
        raise DomainError(422, "Measurement must be a number in millimetres")
    if isinstance(value, (int, float)):
        number = float(value)
        unit = explicit_unit or ""
    elif isinstance(value, str):
        text = value.strip()
        match = _NUMBER_RE.search(text.replace(",", ""))
        if not match:
            raise DomainError(422, f"Cannot parse measurement {value!r}")
        number = float(match.group(0))
        unit = explicit_unit or ("cm" if any(u in text.lower() for u in _CM_UNIT)
                                 else "mm" if any(u in text.lower() for u in _MM_UNIT) else "")
    else:
        raise DomainError(422, "Measurement must be a number in millimetres")

    if unit.lower() in _CM_UNIT:
        return int(round(number * 10))
    if unit.lower() in _MM_UNIT:
        return int(round(number))
    # Bare numbers on the mm endpoint: garment chest/height are ~800-1900 mm
    # or ~80-190 cm. Values below 200 are centimetre label sizes.
    if 0 < number < 200:
        return int(round(number * 10))
    return int(round(number))


def _method_text(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("label", "name", "code", "method"):
            if value.get(key):
                return str(value[key]).strip()
        return ""
    text = str(value).strip() if value is not None else ""
    return text


def method_chest_scale(method: str | None) -> float:
    """Scale a recorded chest value to a canonical full-circumference millimetre basis."""
    text = (method or "").lower()
    if any(marker in text for marker in _HALF_CHEST_MARKERS):
        return 2.0
    return 1.0


def method_height_scale(method: str | None) -> float:
    # Garment length / height measurements are already full linear dimensions.
    return 1.0


def canonical_chest_mm(raw_mm: int, method: str | None) -> int:
    return int(round(raw_mm * method_chest_scale(method)))


def canonical_height_mm(raw_mm: int, method: str | None) -> int:
    return int(round(raw_mm * method_height_scale(method)))


def direction_of(delta_mm: int) -> str:
    if delta_mm < 0:
        return "tight"
    if delta_mm > 0:
        return "loose"
    return "exact"


def direction_factor(chest_delta_mm: int, height_delta_mm: int, stretch: int) -> tuple[float, dict[str, Any]]:
    """Return a [0,1] direction compatibility factor and the diagnostic view.

    Negative signed deltas mean the spare is smaller than the original (偏紧);
    positive mean larger (偏松). Elasticity (stretch 0..4) relieves tightness.
    """
    stretch = max(0, min(4, int(stretch or 0)))
    relief = 1.0 - 0.09 * stretch  # stretch 4 removes up to 36% of tight risk

    def risk(delta: int, tight_scale: float, loose_scale: float, *, tight_relief: bool) -> float:
        if delta < 0:
            r = min(1.0, -delta / tight_scale)
            return r * relief if tight_relief else r
        if delta > 0:
            return min(1.0, delta / loose_scale)
        return 0.0

    chest_tight_risk = risk(chest_delta_mm, CHEST_TIGHT_SCALE_MM, CHEST_LOOSE_SCALE_MM, tight_relief=True)
    chest_loose_risk = risk(chest_delta_mm, CHEST_TIGHT_SCALE_MM, CHEST_LOOSE_SCALE_MM, tight_relief=False)
    height_tight_risk = risk(height_delta_mm, HEIGHT_TIGHT_SCALE_MM, HEIGHT_LOOSE_SCALE_MM, tight_relief=True)
    height_loose_risk = risk(height_delta_mm, HEIGHT_TIGHT_SCALE_MM, HEIGHT_LOOSE_SCALE_MM, tight_relief=False)
    # The chest is the binding dimension for closing a costume; weight it most.
    total_risk = max(chest_tight_risk, chest_loose_risk * 0.8,
                     height_tight_risk * 0.7, height_loose_risk * 0.5)
    factor = round(max(0.05, 1.0 - 0.9 * total_risk), 6)
    view = {
        "chest_direction": direction_of(chest_delta_mm),
        "height_direction": direction_of(height_delta_mm),
        "chest_tight_risk": round(chest_tight_risk, 6),
        "chest_loose_risk": round(chest_loose_risk, 6),
        "height_tight_risk": round(height_tight_risk, 6),
        "height_loose_risk": round(height_loose_risk, 6),
        "direction_risk": round(total_risk, 6),
    }
    return factor, view


def combine_confidence(learned_vote: float, direction_factor: float,
                       evidence_success: int, evidence_failure: int,
                       case_failed: bool) -> float:
    """Blend the Gower learned vote with direction and live wear evidence.

    Returns the final stored fit confidence in [0, 1].
    """
    base = learned_vote * direction_factor
    total = evidence_success + evidence_failure
    if total > 0:
        evidence_rate = (evidence_success + 0.5) / (total + 1)  # Bayesian smoothing
        confidence = 0.7 * base + 0.3 * evidence_rate
    else:
        confidence = base
    if case_failed:
        # The named wearer actually failed movement in this very candidate.
        confidence = min(confidence, 0.15)
    return round(max(0.0, min(1.0, confidence)), 6)


_MEASUREMENT_SIGNAL_KEYS = frozenset(_CHEST_KEYS + _METHOD_KEYS + _RECORD_LIST_KEYS)


def has_measurement_payload(payload: Any) -> bool:
    """True when an existing damage/custody payload also carries 量法/mm fields."""
    return isinstance(payload, dict) and any(key in payload for key in _MEASUREMENT_SIGNAL_KEYS)


def parse_measurement_payload(payload: Any) -> list[dict[str, Any]]:
    """Normalise single/batch measurement requests into ledger item dicts."""
    if isinstance(payload, list):
        raw_items = payload
    elif isinstance(payload, dict):
        wrapped = None
        for key in _RECORD_LIST_KEYS:
            if isinstance(payload.get(key), list):
                wrapped = payload[key]
                break
        raw_items = wrapped if wrapped is not None else [payload]
    else:
        raise DomainError(422, "Measurement payload must be an object or a list of objects")

    items: list[dict[str, Any]] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            raise DomainError(422, "Each measurement record must be an object")
        method = _method_text(_first_present(raw, _METHOD_KEYS))
        if not method:
            raise DomainError(422, "Measurement method (量法) is required")
        chest_raw = _first_present(raw, _CHEST_KEYS)
        height_raw = _first_present(raw, _HEIGHT_KEYS)
        if chest_raw is None or height_raw is None:
            raise DomainError(422, "Both chest_mm and height_mm actual measurements are required")
        chest_mm = coerce_mm(chest_raw)
        height_mm = coerce_mm(height_raw)
        outfit = _first_present(raw, _OUTFIT_KEYS)
        outfit = str(outfit).strip() if outfit is not None and str(outfit).strip() else None
        note = _first_present(raw, _NOTE_KEYS)
        reason = _first_present(raw, _REASON_KEYS)
        items.append({
            "outfit": outfit,
            "chest_mm": chest_mm,
            "height_mm": height_mm,
            "method": method[:80],
            "note": str(note).strip() if note is not None and str(note).strip() else None,
            "correction_reason": str(reason).strip() if reason is not None and str(reason).strip() else None,
        })
    if not items:
        raise DomainError(422, "At least one measurement record is required")
    return items


def record_measurements(conn, case_row: dict[str, Any] | None, items: list[dict[str, Any]],
                        actor: str, *, correction: bool) -> list[dict[str, Any]]:
    """Append measurement ledger rows. ``case_row`` is None for standalone outfit records."""
    case_code = case_row["code"] if case_row is not None else None
    default_outfit = case_row["original"] if case_row is not None else None
    saved: list[dict[str, Any]] = []
    for item in items:
        outfit = item["outfit"] or default_outfit
        if outfit is None:
            raise DomainError(422, "outfit is required for measurements not attached to a damage case")
        garment = conn.execute(
            "SELECT code FROM costume_stock WHERE code=%s", (outfit,)).fetchone()
        if garment is None:
            raise DomainError(404, f"Wardrobe piece {outfit} is not registered")
        corrects = None
        if correction:
            previous = conn.execute(
                "SELECT id FROM garment_measurements WHERE outfit=%s "
                "ORDER BY id DESC LIMIT 1", (outfit,)).fetchone()
            if previous is not None:
                corrects = previous["id"]
        row = conn.execute(
            "INSERT INTO garment_measurements"
            "(case_code,outfit,chest_mm,height_mm,method,method_note,is_correction,corrects_id,"
            "correction_reason,recorded_by) VALUES "
            "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
            (case_code, outfit, item["chest_mm"], item["height_mm"], item["method"],
             item["note"], correction, corrects, item["correction_reason"], actor),
        ).fetchone()
        saved.append(row)
    return saved


def latest_map(conn) -> dict[str, dict[str, Any]]:
    """Current (latest appended) measurement per outfit."""
    rows = conn.execute(
        "SELECT DISTINCT ON (outfit) outfit, id, case_code, chest_mm, height_mm, method, "
        "is_correction, recorded_by, recorded_at "
        "FROM garment_measurements ORDER BY outfit, id DESC"
    ).fetchall()
    return {row["outfit"]: dict(row) for row in rows}


def latest_for_outfit(conn, outfit: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM garment_measurements WHERE outfit=%s ORDER BY id DESC LIMIT 1",
        (outfit,)).fetchone()
    return dict(row) if row else None


def outfit_size(outfit_stock: dict[str, Any], measurement: dict[str, Any] | None) -> dict[str, Any]:
    """Resolve the canonical millimetre size of a spare from ledger or label cm."""
    if measurement is not None:
        method = measurement["method"]
        return {
            "chest_mm": canonical_chest_mm(measurement["chest_mm"], method),
            "height_mm": canonical_height_mm(measurement["height_mm"], method),
            "raw_chest_mm": measurement["chest_mm"],
            "raw_height_mm": measurement["height_mm"],
            "method": method,
            "basis": "mm-measured",
            "measurement_id": measurement["id"],
        }
    return {
        "chest_mm": int(outfit_stock["chest_cm"]) * 10,
        "height_mm": int(outfit_stock["height_cm"]) * 10,
        "raw_chest_mm": int(outfit_stock["chest_cm"]) * 10,
        "raw_height_mm": int(outfit_stock["height_cm"]) * 10,
        "method": None,
        "basis": "cm-label",
        "measurement_id": None,
    }


def case_reference_size(conn, case_row: dict[str, Any], role_row: dict[str, Any] | None = None) -> dict[str, Any]:
    """The original garment's actual size is the direction reference."""
    original = conn.execute(
        "SELECT * FROM costume_stock WHERE code=%s", (case_row["original"],)).fetchone()
    measurement = latest_for_outfit(conn, case_row["original"])
    if original is not None:
        size = outfit_size(dict(original), measurement)
    elif role_row is not None:
        size = {"chest_mm": int(role_row["chest_cm"]) * 10,
                "height_mm": int(role_row["height_cm"]) * 10,
                "raw_chest_mm": int(role_row["chest_cm"]) * 10,
                "raw_height_mm": int(role_row["height_cm"]) * 10,
                "method": None, "basis": "role-label", "measurement_id": None}
    else:
        raise DomainError(404, "Original garment measurements are unavailable")
    size["outfit"] = case_row["original"]
    return size


def list_for_case(conn, code: str) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(
        "SELECT * FROM garment_measurements WHERE case_code=%s ORDER BY id", (code,)).fetchall()]
