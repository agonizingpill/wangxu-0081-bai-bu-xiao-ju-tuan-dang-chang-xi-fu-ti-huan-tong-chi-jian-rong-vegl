"""A dress call binds a physical outfit, actor measurements and stage palette."""
from typing import Annotated
from pydantic import BaseModel, Field, StringConstraints
from core.errors import DomainError

Code = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9-]{2,35}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True,min_length=3,max_length=120)]


class DressCallInput(BaseModel):
    code: Code
    production: Label


class RoleInput(BaseModel):
    code: Code
    performer: Code
    palette: Code
    silhouette: Code
    chest_cm: int = Field(ge=45, le=180, strict=True)
    height_cm: int = Field(ge=90, le=230, strict=True)
    fast_change: bool
    original: Code


def add_call(conn, data):
    return conn.execute(
        "INSERT INTO dress_calls(code,production) VALUES (%s,%s) RETURNING *",
        (data.code, data.production),
    ).fetchone()


def cast(conn, call, data):
    if not conn.execute("SELECT 1 FROM dress_calls WHERE code=%s FOR UPDATE", (call,)).fetchone():
        raise DomainError(404, "Dress call not registered")
    garment = conn.execute(
        "SELECT s.* FROM costume_stock s WHERE s.code=%s AND NOT EXISTS("
        "SELECT 1 FROM temporary_custody h WHERE h.original=s.code)",
        (data.original,),
    ).fetchone()
    if garment is None or (garment["palette"], garment["silhouette"]) != (data.palette, data.silhouette):
        raise DomainError(409, "The original wardrobe piece must be available in the assigned palette and silhouette")
    if data.fast_change and not garment["quick_release"]:
        raise DomainError(409, "A fast-change performer needs a quick-release original")
    row = conn.execute(
        "INSERT INTO cast_roles(code,call,performer,palette,silhouette,chest_cm,height_cm,fast_change) "
        "VALUES (%(code)s,%(call)s,%(performer)s,%(palette)s,%(silhouette)s,%(chest_cm)s,%(height_cm)s,%(fast_change)s) "
        "RETURNING *", {**data.model_dump(), "call": call},
    ).fetchone()
    conn.execute("INSERT INTO current_wardrobe(role,outfit) VALUES (%s,%s)", (data.code, data.original))
    return row


class StockInput(BaseModel):
    code: Code
    palette: Code
    silhouette: Code
    chest_cm: int = Field(ge=45, le=180, strict=True)
    height_cm: int = Field(ge=90, le=230, strict=True)
    stretch: int = Field(ge=0, le=4, strict=True)
    quick_release: bool


def outfit(conn,data):
    return conn.execute(
        "INSERT INTO costume_stock(code,palette,silhouette,chest_cm,height_cm,stretch,quick_release) "
        "VALUES (%(code)s,%(palette)s,%(silhouette)s,%(chest_cm)s,%(height_cm)s,%(stretch)s,%(quick_release)s) "
        "RETURNING *",data.model_dump(),
    ).fetchone()


def cast_role(conn,code,*,lock=False):
    record=conn.execute("SELECT * FROM cast_roles WHERE code=%s"+(" FOR UPDATE" if lock else ""),
                        (code,)).fetchone()
    if record is None:
        raise DomainError(404,"Actor role not booked at the dress call")
    return record


def attached(conn,role):
    row=conn.execute("SELECT outfit FROM current_wardrobe WHERE role=%s",(role,)).fetchone()
    if row is None:
        raise DomainError(409,"The actor has no issued original outfit")
    return row["outfit"]
