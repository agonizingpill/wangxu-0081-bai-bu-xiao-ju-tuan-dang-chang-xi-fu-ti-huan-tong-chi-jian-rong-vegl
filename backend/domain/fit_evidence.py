"""Actual try-on evidence (穿成 / 穿败) fed back into the candidate judgment."""
from __future__ import annotations

import re
from typing import Any

from core.errors import DomainError
from domain import measurements as mm
from domain import wardrobe_register as reg

_PERFORMER_KEYS = (
    "performer", "performer_code", "actor", "actor_code", "wearer", "name",
    "performerName", "演员", "表演者", "穿用演员", "试穿演员",
)
_OUTFIT_KEYS = (
    "outfit", "outfit_code", "garment", "costume", "costume_code", "stock_code",
    "outfit_ref", "spare", "备服", "备服编号", "戏服编号", "服装编号",
)
_TICKET_KEYS = (
    "ticket", "ticket_ref", "fit_ticket", "fitting_ticket", "trial_ticket",
    "witness_ticket", "ticket_code", "ref",
    "试穿单", "试穿单号", "单据号", "票据",
)
_PASSED_KEYS = (
    "movement_passed", "movementPassed", "passed", "success", "succeeded",
    "fit_passed", "movement_ok", "ok", "result",
    "movement", "穿成", "是否通过", "通过", "试穿成功", "成功",
)
_NOTE_KEYS = ("note", "memo", "comment", "evidence_note", "备注", "说明")

_TRUE = {"true", "1", "yes", "y", "pass", "passed", "ok", "success", "succeeded",
         "true ", "成功", "通过", "穿成", "是", "合格"}
_FALSE = {"false", "0", "no", "n", "fail", "failed", "failure", "reject", "rejected",
          "失败", "穿败", "不通过", "否", "不合格"}

_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,35}$")


def _first(raw: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in raw and raw[key] is not None:
            return raw[key]
    lowered = {str(k).strip().lower(): v for k, v in raw.items()}
    for key in keys:
        if key.lower() in lowered and lowered[key.lower()] is not None:
            return lowered[key.lower()]
    return None


def parse_passed(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0
    text = str(value).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise DomainError(422, f"Cannot interpret try-on outcome {value!r} as passed/failed")


def parse_evidence_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise DomainError(422, "Try-on evidence payload must be an object")
    performer = _first(payload, _PERFORMER_KEYS)
    outfit = _first(payload, _OUTFIT_KEYS)
    ticket = _first(payload, _TICKET_KEYS)
    passed_raw = _first(payload, _PASSED_KEYS)
    note = _first(payload, _NOTE_KEYS)
    if performer is None or outfit is None or ticket is None or passed_raw is None:
        raise DomainError(422, "performer, outfit, ticket and movement_passed are required")
    performer = str(performer).strip()
    outfit = str(outfit).strip()
    ticket = str(ticket).strip()
    if not _CODE_RE.match(ticket):
        # Tickets in this system use the same tag alphabet; keep Chinese-free codes.
        raise DomainError(422, "ticket must look like FIT-A / TRIAL-01 style code")
    return {
        "performer": performer,
        "outfit": outfit,
        "ticket": ticket,
        "movement_passed": parse_passed(passed_raw),
        "note": str(note).strip() if note is not None and str(note).strip() else None,
    }


def _direction_snapshot(conn, case_row: dict[str, Any], outfit_code: str) -> dict[str, Any]:
    try:
        ref = mm.case_reference_size(conn, case_row)
        stock = conn.execute("SELECT * FROM costume_stock WHERE code=%s", (outfit_code,)).fetchone()
        measurement = mm.latest_for_outfit(conn, outfit_code)
        size = mm.outfit_size(dict(stock) if stock else {"chest_cm": 0, "height_cm": 0}, measurement)
        dc = size["chest_mm"] - ref["chest_mm"]
        dh = size["height_mm"] - ref["height_mm"]
        return {"chest_delta_mm": dc, "height_delta_mm": dh,
                "chest_direction": mm.direction_of(dc), "height_direction": mm.direction_of(dh)}
    except DomainError:
        return {"chest_delta_mm": None, "height_delta_mm": None,
                "chest_direction": None, "height_direction": None}


def record_evidence(conn, case_row: dict[str, Any], data: dict[str, Any], actor: str) -> dict[str, Any]:
    """Validate the wearer and append (or idempotently update by ticket) an outcome."""
    role = reg.cast_role(conn, case_row["role"])
    if data["performer"] != role["performer"]:
        raise DomainError(409, "Only the booked performer's actual try-on counts as evidence")
    garment = conn.execute("SELECT code FROM costume_stock WHERE code=%s", (data["outfit"],)).fetchone()
    if garment is None:
        raise DomainError(404, f"Wardrobe piece {data['outfit']} is not registered")
    snap = _direction_snapshot(conn, case_row, data["outfit"])
    row = conn.execute(
        "INSERT INTO fit_evidence"
        "(case_code,outfit,performer,ticket,movement_passed,chest_delta_mm,height_delta_mm,"
        "chest_direction,height_direction,note,checked_by) VALUES "
        "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (ticket) DO UPDATE SET movement_passed=EXCLUDED.movement_passed,"
        " chest_delta_mm=EXCLUDED.chest_delta_mm, height_delta_mm=EXCLUDED.height_delta_mm,"
        " chest_direction=EXCLUDED.chest_direction, height_direction=EXCLUDED.height_direction,"
        " note=EXCLUDED.note, checked_by=EXCLUDED.checked_by, created_at=now() "
        "RETURNING *",
        (case_row["code"], data["outfit"], data["performer"], data["ticket"],
         data["movement_passed"], snap["chest_delta_mm"], snap["height_delta_mm"],
         snap["chest_direction"], snap["height_direction"], data["note"], actor),
    ).fetchone()
    return dict(row)


def record_witness_success(conn, case_row: dict[str, Any], witness: dict[str, Any], actor: str) -> dict[str, Any]:
    """Mirror a formal passing witness into the evidence ledger."""
    data = {
        "performer": conn.execute(
            "SELECT performer FROM cast_roles WHERE code=%s", (case_row["role"],)).fetchone()["performer"],
        "outfit": witness["outfit"], "ticket": witness["ticket"],
        "movement_passed": True, "note": "Formal movement witness",
    }
    return record_evidence(conn, case_row, data, actor)


def aggregate_by_outfit(conn) -> dict[str, tuple[int, int]]:
    """Aggregate all actual outcomes per physical outfit, including formal witnesses."""
    rows = conn.execute(
        "SELECT outfit, sum(ok) AS ok, sum(bad) AS bad FROM ("
        "  SELECT outfit, 1 AS ok, 0 AS bad FROM performer_witnesses "
        "  UNION ALL "
        "  SELECT outfit, CASE WHEN movement_passed THEN 1 ELSE 0 END AS ok, "
        "         CASE WHEN movement_passed THEN 0 ELSE 1 END AS bad FROM fit_evidence"
        ") e GROUP BY outfit"
    ).fetchall()
    return {row["outfit"]: (int(row["ok"] or 0), int(row["bad"] or 0)) for row in rows}


def case_failed_outfits(conn, code: str) -> set[str]:
    rows = conn.execute(
        "SELECT DISTINCT outfit FROM fit_evidence WHERE case_code=%s AND movement_passed=false",
        (code,)).fetchall()
    return {row["outfit"] for row in rows}


def list_for_case(conn, code: str) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(
        "SELECT * FROM fit_evidence WHERE case_code=%s ORDER BY id", (code,)).fetchall()]
