"""Witness the actual wearer and atomically replace the cast assignment."""
from pydantic import BaseModel
from core.errors import DomainError
from domain import candidate_rack, wardrobe_register as reg


class WitnessInput(BaseModel):
    performer: reg.Code
    outfit: reg.Code
    ticket: reg.Code
    movement_passed: bool


class HandoffInput(BaseModel):
    handoff_ref: reg.Code


def witness(conn,row,data,actor):
    person=reg.cast_role(conn,row["role"])
    if person["performer"]!=data.performer or not data.movement_passed:
        raise DomainError(409,"The named performer must actually pass movement in the spare outfit")
    candidate_rack.verify_fit(conn,row["code"],data.outfit)
    return conn.execute(
        "INSERT INTO performer_witnesses(case_code,outfit,ticket,checked_by) VALUES (%s,%s,%s,%s) RETURNING *",
        (row["code"],data.outfit,data.ticket,actor),
    ).fetchone()


def issue(conn,row,data,actor):
    code=row["code"]
    hold=conn.execute("SELECT * FROM temporary_custody WHERE case_code=%s",(code,)).fetchone()
    fit=conn.execute("SELECT * FROM performer_witnesses WHERE case_code=%s",(code,)).fetchone()
    if hold is None or fit is None:
        raise DomainError(409,"Attach pending original custody and the performer's actual movement witness")
    reg.cast_role(conn,row["role"],lock=True)
    if reg.attached(conn,row["role"])!=row["original"] or fit["outfit"] not in {x["code"] for x in candidate_rack.available(conn)}:
        raise DomainError(409,"Another cast assignment changed this outfit inventory")
    conn.execute("UPDATE current_wardrobe SET outfit=%s WHERE role=%s",(fit["outfit"],row["role"]))
    card=conn.execute(
        "INSERT INTO substitution_cards(case_code,bag_ref,handoff_ref,approved_by) VALUES (%s,%s,%s,%s) RETURNING *",
        (code,hold["bag_ref"],data.handoff_ref,actor),
    ).fetchone()
    conn.execute("UPDATE substitution_cases SET state='replaced' WHERE code=%s",(code,))
    return card
