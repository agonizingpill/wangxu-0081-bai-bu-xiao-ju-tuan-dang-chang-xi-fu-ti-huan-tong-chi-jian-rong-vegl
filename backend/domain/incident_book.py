"""Register the damaged original and its separate pending custody bag."""
from pydantic import BaseModel
from core.errors import DomainError
from domain import wardrobe_register as reg


class CaseInput(BaseModel):
    code: reg.Code
    role: reg.Code
    original: reg.Code
    damage_memo: reg.Label


class CustodyInput(BaseModel):
    original: reg.Code
    bag_ref: reg.Code
    rack: reg.Code


def open_case(conn,data):
    reg.cast_role(conn,data.role,lock=True)
    if reg.attached(conn,data.role)!=data.original:
        raise DomainError(409,"Only report an original currently issued to this performer and call")
    return conn.execute(
        "INSERT INTO substitution_cases(code,role,original,damage_memo) "
        "VALUES (%(code)s,%(role)s,%(original)s,%(damage_memo)s) RETURNING *",data.model_dump(),
    ).fetchone()


def find(conn,code,*,lock=False,state=None):
    rec=conn.execute("SELECT * FROM substitution_cases WHERE code=%s"+(" FOR UPDATE" if lock else " FOR SHARE"),
                     (code,)).fetchone()
    if rec is None:
        raise DomainError(404,"Costume substitution case not found")
    if state is not None and rec["state"]!=state:
        raise DomainError(409,f"Costume case must be {state}")
    return rec


def custody(conn,row,data,actor):
    if row["state"]=="replaced" or row["original"]!=data.original:
        raise DomainError(409,"Seal the original pending outfit by its own wardrobe tag")
    return conn.execute(
        "INSERT INTO temporary_custody(case_code,original,bag_ref,rack,checked_by) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING *",(row["code"],data.original,data.bag_ref,data.rack,actor),
    ).fetchone()
