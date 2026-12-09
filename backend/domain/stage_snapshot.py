"""Immutable snapshots of the candidate list at stage-ticket signature time."""
from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def freeze(conn, case_code: str, handoff_ref: str, actor: str, alternatives: list[dict]) -> dict:
    snapshot = _json_safe({"alternatives": alternatives, "frozen_by": actor})
    row = conn.execute(
        "INSERT INTO signed_list_snapshots(case_code,handoff_ref,snapshot,frozen_by) "
        "VALUES (%s,%s,%s,%s) "
        "ON CONFLICT (case_code) DO UPDATE SET handoff_ref=EXCLUDED.handoff_ref,"
        " snapshot=EXCLUDED.snapshot, frozen_by=EXCLUDED.frozen_by, frozen_at=now() "
        "RETURNING *",
        (case_code, handoff_ref, Jsonb(snapshot, dumps=lambda obj: json.dumps(obj, ensure_ascii=False)), actor),
    ).fetchone()
    return dict(row)


def get(conn, case_code: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM signed_list_snapshots WHERE case_code=%s", (case_code,)).fetchone()
    return dict(row) if row else None
