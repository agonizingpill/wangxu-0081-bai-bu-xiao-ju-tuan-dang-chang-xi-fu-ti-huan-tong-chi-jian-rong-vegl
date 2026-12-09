"""Wardrobe substitution from damage and Gower ranking to stage custody."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from domain import candidate_rack,incident_book,stage_handoff,wardrobe_register as reg

router=APIRouter(tags=["Stage costume substitutions"])


@router.post("/outfits",status_code=201)
def outfit(data:reg.StockInput,_user=Depends(allow("admin"))):
    with transaction() as conn:
        return reg.outfit(conn,data)


@router.post("/calls", status_code=201)
def add_call(data: reg.DressCallInput, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return reg.add_call(conn, data)


@router.post("/calls/{code}/roles", status_code=201)
def cast(code: reg.Code, data: reg.RoleInput, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return reg.cast(conn, code, data)


@router.get("/roles/{code}")
def role(code:reg.Code,_user=Depends(allow())):
    with transaction() as conn:
        return {"role":reg.cast_role(conn,code),"current_outfit":reg.attached(conn,code)}


@router.post("/damage",status_code=201)
def damage(data:incident_book.CaseInput,_user=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return incident_book.open_case(conn,data)


@router.get("/damage/{code}")
def detail(code:reg.Code,_user=Depends(allow())):
    with transaction() as conn:
        row=incident_book.find(conn,code)
        pending=conn.execute("SELECT * FROM temporary_custody WHERE case_code=%s",(code,)).fetchone()
        card=conn.execute("SELECT * FROM substitution_cards WHERE case_code=%s",(code,)).fetchone()
        return {"case":row,"original_custody":pending,"alternatives":candidate_rack.results(conn,code),"handoff":card}


@router.post("/damage/{code}/custody",status_code=201)
def custody(code:reg.Code,data:incident_book.CustodyInput,user=Depends(allow("operator"))):
    with transaction() as conn:
        return incident_book.custody(conn,incident_book.find(conn,code,lock=True),data,user["username"])


@router.post("/damage/{code}/rank",status_code=202)
def rank(code:reg.Code,_user=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return candidate_rack.queue(conn,incident_book.find(conn,code,lock=True,state="review"))


@router.post("/damage/{code}/fitting",status_code=201)
def fit(code:reg.Code,data:stage_handoff.WitnessInput,user=Depends(allow("operator"))):
    with transaction() as conn:
        return stage_handoff.witness(conn,incident_book.find(conn,code,lock=True,state="ranked"),data,user["username"])


@router.post("/damage/{code}/handoff",status_code=201)
def handoff(code:reg.Code,data:stage_handoff.HandoffInput,user=Depends(allow("admin"))):
    with transaction() as conn:
        return stage_handoff.issue(conn,incident_book.find(conn,code,lock=True,state="ranked"),data,user["username"])
