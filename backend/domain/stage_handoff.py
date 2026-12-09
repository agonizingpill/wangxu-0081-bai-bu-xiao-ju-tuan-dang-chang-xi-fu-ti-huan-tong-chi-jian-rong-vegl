"""Witness the actual wearer and atomically replace the cast assignment."""
from pydantic import BaseModel, model_validator

from core.errors import DomainError
from domain import candidate_rack, fit_evidence, stage_snapshot, wardrobe_register as reg


class WitnessInput(BaseModel):
    performer: reg.Code
    outfit: reg.Code
    ticket: reg.Code
    movement_passed: bool

    @model_validator(mode="before")
    @classmethod
    def _accept_outcome_aliases(cls, raw):
        if isinstance(raw, dict):
            if "movement_passed" not in raw:
                for key in ("passed", "success", "succeeded", "fit_passed", "movement_ok",
                            "ok", "result", "穿成", "是否通过", "通过", "试穿成功", "成功"):
                    if key in raw and raw[key] is not None:
                        value = raw[key]
                        if isinstance(value, str):
                            value = value.strip().lower() not in (
                                "false", "0", "no", "fail", "failed", "failure",
                                "失败", "穿败", "不通过", "否", "不合格")
                        raw = {**raw, "movement_passed": value}
                        break
        return raw


class HandoffInput(BaseModel):
    handoff_ref: reg.Code


def witness(conn, row, data, actor):
    person = reg.cast_role(conn, row["role"])
    if person["performer"] != data.performer or not data.movement_passed:
        raise DomainError(409, "The named performer must actually pass movement in the spare outfit")
    candidate_rack.verify_fit(conn, row["code"], data.outfit)
    witness_row = conn.execute(
        "INSERT INTO performer_witnesses(case_code,outfit,ticket,checked_by) VALUES (%s,%s,%s,%s) RETURNING *",
        (row["code"], data.outfit, data.ticket, actor),
    ).fetchone()
    # The formal passing witness is also 穿成 evidence for the judgment layer.
    fit_evidence.record_witness_success(conn, row, dict(witness_row), actor)
    # Recompute so the recorded success is reflected in the persisted list/conclusions.
    candidate_rack.compute_ranks(conn, row["code"], row=row)
    return witness_row


def record_failed_attempt(conn, row, data, actor):
    """Retain a real 穿败 attempt; it disqualifies that candidate for this case."""
    if data.movement_passed:
        return witness(conn, row, data, actor)
    payload = {
        "performer": data.performer,
        "outfit": data.outfit,
        "ticket": data.ticket,
        "movement_passed": False,
        "note": "Movement check failed at the fitting",
    }
    evidence_row = fit_evidence.record_evidence(conn, row, payload, actor)
    candidate_rack.compute_ranks(conn, row["code"], row=row)
    return {"passed": False, "evidence": evidence_row,
            "alternatives": candidate_rack.results(conn, row["code"])}


def issue(conn, row, data, actor):
    code = row["code"]
    hold = conn.execute("SELECT * FROM temporary_custody WHERE case_code=%s", (code,)).fetchone()
    fit = conn.execute("SELECT * FROM performer_witnesses WHERE case_code=%s", (code,)).fetchone()
    if hold is None or fit is None:
        raise DomainError(409, "Attach pending original custody and the performer's actual movement witness")
    reg.cast_role(conn, row["role"], lock=True)
    if reg.attached(conn, row["role"]) != row["original"] or fit["outfit"] not in {x["code"] for x in candidate_rack.available(conn)}:
        raise DomainError(409, "Another cast assignment changed this outfit inventory")
    conn.execute("UPDATE current_wardrobe SET outfit=%s WHERE role=%s", (fit["outfit"], row["role"]))
    card = conn.execute(
        "INSERT INTO substitution_cards(case_code,bag_ref,handoff_ref,approved_by) VALUES (%s,%s,%s,%s) RETURNING *",
        (code, hold["bag_ref"], data.handoff_ref, actor),
    ).fetchone()
    conn.execute("UPDATE substitution_cases SET state='replaced' WHERE code=%s", (code,))
    # Freeze the exact list and conclusions signed at this moment. Late
    # measurement corrections append records but never touch this snapshot or
    # the backup_ranks rows of the replaced case.
    alternatives = [dict(a) for a in candidate_rack.results(conn, code)]
    stage_snapshot.freeze(conn, code, data.handoff_ref, actor, alternatives)
    conn.execute("UPDATE backup_ranks SET frozen_at=now() WHERE case_code=%s", (code,))
    return card
