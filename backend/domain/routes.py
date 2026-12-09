"""Wardrobe substitution from damage and Gower ranking to stage custody."""
from fastapi import APIRouter, Body, Depends
from pydantic import ValidationError

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain import (
    candidate_rack,
    fit_evidence,
    incident_book,
    measurements as mm,
    stage_handoff,
    stage_snapshot,
    wardrobe_register as reg,
)

router = APIRouter(tags=["Stage costume substitutions"])


@router.post("/outfits", status_code=201)
def outfit(data: reg.StockInput, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return reg.outfit(conn, data)


@router.post("/calls", status_code=201)
def add_call(data: reg.DressCallInput, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return reg.add_call(conn, data)


@router.post("/calls/{code}/roles", status_code=201)
def cast(code: reg.Code, data: reg.RoleInput, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return reg.cast(conn, code, data)


@router.get("/roles/{code}")
def role(code: reg.Code, _user=Depends(allow())):
    with transaction() as conn:
        return {"role": reg.cast_role(conn, code), "current_outfit": reg.attached(conn, code)}


@router.post("/damage", status_code=201)
def damage(payload: dict = Body(...), user=Depends(allow("operator", "admin"))):
    # Accept the original CaseInput contract while allowing the costume team to
    # append millimetre actuals and 量法 directly to the damage report.
    try:
        data = incident_book.CaseInput.model_validate(payload)
    except ValidationError as exc:
        raise DomainError(422, f"Invalid damage report: {exc.errors()[0]['msg']}") from None
    with transaction() as conn:
        case = incident_book.open_case(conn, data)
        if mm.has_measurement_payload(payload):
            items = mm.parse_measurement_payload(payload)
            wrapped_batch = any(isinstance(payload.get(key), list) for key in mm._RECORD_LIST_KEYS)
            if not wrapped_batch:
                # A top-level measurement belongs to the reported original piece.
                for item in items:
                    if item["outfit"] is None:
                        item["outfit"] = data.original
            mm.record_measurements(conn, case, items, user["username"], correction=False)
        return case


@router.get("/damage/{code}")
def detail(code: reg.Code, _user=Depends(allow())):
    with transaction() as conn:
        row = incident_book.find(conn, code)
        pending = conn.execute("SELECT * FROM temporary_custody WHERE case_code=%s", (code,)).fetchone()
        card = conn.execute("SELECT * FROM substitution_cards WHERE case_code=%s", (code,)).fetchone()
        alternatives = candidate_rack.results(conn, code)
        return {
            "case": row,
            "original_custody": pending,
            "alternatives": alternatives,
            # Vocabulary aliases for the waiting/candidate list.
            "waitlist": alternatives,
            "candidates": alternatives,
            "handoff": card,
            "frozen": card is not None,
            "measurements": mm.list_for_case(conn, code),
            "evidence": fit_evidence.list_for_case(conn, code),
            "snapshot": stage_snapshot.get(conn, code),
        }


@router.get("/damage/{code}/candidates")
def candidates(code: reg.Code, _user=Depends(allow())):
    with transaction() as conn:
        incident_book.find(conn, code)
        rows = candidate_rack.results(conn, code)
        return {"case_code": code, "candidates": rows, "alternatives": rows, "waitlist": rows}


@router.post("/damage/{code}/custody", status_code=201)
def custody(code: reg.Code, data: incident_book.CustodyInput, user=Depends(allow("operator"))):
    with transaction() as conn:
        return incident_book.custody(conn, incident_book.find(conn, code, lock=True), data, user["username"])


def _request_rank(conn, code: str) -> dict:
    row = incident_book.find(conn, code, lock=True)
    if row["state"] not in ("review", "queued", "ranked"):
        raise DomainError(
            409,
            f"Costume case cannot be ranked in state {row['state']} (signed lists are frozen)",
        )
    # queue() reuses an already-queued job for the same ticket, so retrying a
    # rank never enqueues duplicates or regenerates candidate rows.
    return candidate_rack.queue(conn, row)


@router.post("/damage/{code}/rank", status_code=202)
def rank(code: reg.Code, _user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return _request_rank(conn, code)


@router.post("/damage/{code}/rank/retry", status_code=202)
def rank_retry(code: reg.Code, _user=Depends(allow("operator", "admin"))):
    """Retry a ticket: candidates are upserted, never duplicated."""
    with transaction() as conn:
        return _request_rank(conn, code)


@router.post("/damage/rank-batch", status_code=200)
def rank_batch(payload: dict = Body(default={}), _user=Depends(allow("operator", "admin"))):
    """Synchronously rank many tickets in one pass (high-volume continuity path)."""
    codes = payload.get("codes") if isinstance(payload, dict) else None
    with transaction() as conn:
        if not codes:
            codes = [
                row["code"]
                for row in conn.execute(
                    "SELECT code FROM substitution_cases WHERE state IN ('review','ranked') ORDER BY code"
                ).fetchall()
            ]
        return {"count": len(codes), "results": candidate_rack.rank_many(conn, codes)}


@router.post("/damage/{code}/fitting", status_code=201)
def fit(code: reg.Code, data: stage_handoff.WitnessInput, user=Depends(allow("operator"))):
    with transaction() as conn:
        row = incident_book.find(conn, code, lock=True, state="ranked")
        if data.movement_passed:
            return stage_handoff.witness(conn, row, data, user["username"])
        # A failed movement check is retained as 穿败 evidence and reshapes the list.
        return stage_handoff.record_failed_attempt(conn, row, data, user["username"])


@router.post("/damage/{code}/handoff", status_code=201)
def handoff(code: reg.Code, data: stage_handoff.HandoffInput, user=Depends(allow("admin"))):
    with transaction() as conn:
        return stage_handoff.issue(conn, incident_book.find(conn, code, lock=True, state="ranked"),
                                   data, user["username"])


# ---------------------------------------------------------------------------
# Millimetre actuals + measurement methods (量法) inside the damage flow.
# Several path/field spellings are accepted because the补录 step is an
# operational form whose exact labels vary between costume teams.
# ---------------------------------------------------------------------------

def _record_case_measurements(conn, code: str, payload: dict, actor: str, *, correction: bool):
    row = incident_book.find(conn, code, lock=True)
    items = mm.parse_measurement_payload(payload)
    saved = mm.record_measurements(conn, row, items, actor, correction=correction)
    alternatives = None
    refreshed = False
    if row["state"] != "replaced":
        existing = conn.execute(
            "SELECT 1 FROM backup_ranks WHERE case_code=%s LIMIT 1", (code,)).fetchone()
        if existing is not None or row["state"] == "ranked":
            alternatives = candidate_rack.compute_ranks(conn, code, row=row)
            refreshed = True
    return {
        "case_code": code,
        "correction": correction,
        "recorded": [dict(r) for r in saved],
        "refreshed_ranking": refreshed,
        "frozen": row["state"] == "replaced",
        "alternatives": alternatives if alternatives is not None else candidate_rack.results(conn, code),
    }


def _correction_flag(payload: dict) -> bool:
    if not isinstance(payload, dict):
        return False
    flag = payload.get("correction", payload.get("is_correction", payload.get("correction_record")))
    if isinstance(flag, str):
        return flag.strip().lower() in ("true", "1", "yes", "是", "更正", "修正")
    return bool(flag) or bool(payload.get("更正"))


@router.post("/damage/{code}/measurements", status_code=201)
def record_measurements(code: reg.Code, payload: dict = Body(...),
                        user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return _record_case_measurements(conn, code, payload, user["username"],
                                         correction=_correction_flag(payload))


@router.post("/damage/{code}/measure", status_code=201)
def record_measure_alias(code: reg.Code, payload: dict = Body(...),
                         user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return _record_case_measurements(conn, code, payload, user["username"],
                                         correction=_correction_flag(payload))


@router.post("/damage/{code}/measurement", status_code=201)
def record_measurement_alias(code: reg.Code, payload: dict = Body(...),
                            user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return _record_case_measurements(conn, code, payload, user["username"],
                                         correction=_correction_flag(payload))


@router.post("/damage/{code}/measurements/corrections", status_code=201)
def correct_measurements(code: reg.Code, payload: dict = Body(...),
                          user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return _record_case_measurements(conn, code, payload, user["username"], correction=True)


@router.post("/damage/{code}/measurements/correction", status_code=201)
def correct_measurement_alias(code: reg.Code, payload: dict = Body(...),
                              user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return _record_case_measurements(conn, code, payload, user["username"], correction=True)


@router.post("/damage/{code}/corrections", status_code=201)
def corrections_alias(code: reg.Code, payload: dict = Body(...),
                      user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return _record_case_measurements(conn, code, payload, user["username"], correction=True)


@router.get("/damage/{code}/measurements")
def get_measurements(code: reg.Code, _user=Depends(allow())):
    with transaction() as conn:
        incident_book.find(conn, code)
        return {"case_code": code, "records": mm.list_for_case(conn, code),
                "current": mm.latest_map(conn)}


@router.get("/damage/{code}/snapshot")
def get_snapshot(code: reg.Code, _user=Depends(allow())):
    with transaction() as conn:
        incident_book.find(conn, code)
        return {"case_code": code, "snapshot": stage_snapshot.get(conn, code)}


# ---------------------------------------------------------------------------
# Actual try-on evidence (穿成 / 穿败).
# ---------------------------------------------------------------------------

@router.post("/damage/{code}/tryon", status_code=201)
def record_tryon(code: reg.Code, payload: dict = Body(...),
                  user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        row = incident_book.find(conn, code, lock=True)
        data = fit_evidence.parse_evidence_payload(payload)
        saved = fit_evidence.record_evidence(conn, row, data, user["username"])
        alternatives = None
        if row["state"] != "replaced":
            existing = conn.execute(
                "SELECT 1 FROM backup_ranks WHERE case_code=%s LIMIT 1", (code,)).fetchone()
            if existing is not None:
                alternatives = candidate_rack.compute_ranks(conn, code, row=row)
        return {"evidence": saved, "alternatives": alternatives
                if alternatives is not None else candidate_rack.results(conn, code)}


@router.post("/damage/{code}/try-on", status_code=201)
def record_tryon_alias(code: reg.Code, payload: dict = Body(...),
                       user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        row = incident_book.find(conn, code, lock=True)
        data = fit_evidence.parse_evidence_payload(payload)
        saved = fit_evidence.record_evidence(conn, row, data, user["username"])
        return {"evidence": saved, "alternatives": candidate_rack.results(conn, code)}


@router.post("/damage/{code}/evidence", status_code=201)
def record_evidence_alias(code: reg.Code, payload: dict = Body(...),
                          user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        row = incident_book.find(conn, code, lock=True)
        data = fit_evidence.parse_evidence_payload(payload)
        saved = fit_evidence.record_evidence(conn, row, data, user["username"])
        alternatives = candidate_rack.compute_ranks(conn, code, row=row) \
            if row["state"] != "replaced" else candidate_rack.results(conn, code)
        return {"evidence": saved, "alternatives": alternatives}


@router.get("/damage/{code}/evidence")
def get_evidence(code: reg.Code, _user=Depends(allow())):
    with transaction() as conn:
        incident_book.find(conn, code)
        return {"case_code": code, "evidence": fit_evidence.list_for_case(conn, code)}


# Standalone millimetre capture for a wardrobe piece outside a damage case.
@router.post("/outfits/{code}/measurements", status_code=201)
def outfit_measurements(code: reg.Code, payload: dict = Body(...),
                        user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        if conn.execute("SELECT 1 FROM costume_stock WHERE code=%s", (code,)).fetchone() is None:
            raise DomainError(404, f"Wardrobe piece {code} is not registered")
        items = mm.parse_measurement_payload(payload)
        for item in items:
            item["outfit"] = code
        saved = mm.record_measurements(conn, None, items, user["username"], correction=False)
        return {"outfit": code, "recorded": [dict(r) for r in saved]}
