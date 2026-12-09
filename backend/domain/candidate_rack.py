"""Rank physically available wardrobe alternatives.

The Gower five-neighbour vote still learns from the historical trial sheet
(which only records gap magnitude), but candidate comparison now uses the
millimetre actuals of the original and each spare: the signed delta keeps
tight (spare smaller, 偏紧) and loose (spare larger, 偏松) apart instead of
collapsing them to one absolute gap. Recorded wear success/failure evidence
is blended into the final confidence and can disqualify a candidate that was
actually worn and failed.

Candidate rows are upserted on ``(case_code, outfit)`` so retrying a ticket
never creates duplicate candidates. A signed (replaced) case is frozen: its
persisted list is never recomputed by late corrections or retries.
"""
from typing import Any

from core.errors import DomainError
from core.jobs import enqueue
from domain import fit_evidence as evidence
from domain import gower_fit, incident_book, measurements as mm, wardrobe_register as reg

RANK_KIND = "rank_cast_alternative"


def queue(conn, row):
    # Idempotent enqueue: a retry while a job is already queued reuses it.
    existing = conn.execute(
        "SELECT id, kind, status FROM jobs WHERE kind=%s AND status='queued' "
        "AND payload->>'code'=%s ORDER BY id LIMIT 1",
        (RANK_KIND, row["code"]),
    ).fetchone()
    if existing is not None:
        return dict(existing)
    conn.execute("UPDATE substitution_cases SET state='queued' WHERE code=%s", (row["code"],))
    return dict(enqueue(conn, RANK_KIND, {"code": row["code"]}))


def available(conn):
    return conn.execute(
        "SELECT s.* FROM costume_stock s WHERE NOT EXISTS(SELECT 1 FROM current_wardrobe w WHERE w.outfit=s.code) "
        "AND NOT EXISTS(SELECT 1 FROM temporary_custody c WHERE c.original=s.code) ORDER BY s.code",
    ).fetchall()


def results(conn, code):
    return conn.execute(
        "SELECT * FROM backup_ranks WHERE case_code=%s ORDER BY fit_eligible DESC,fit_vote DESC,"
        "gower_distance,outfit",
        (code,),
    ).fetchall()


def verify_fit(conn, code, outfit):
    row = conn.execute("SELECT * FROM backup_ranks WHERE case_code=%s AND outfit=%s", (code, outfit)).fetchone()
    if row is None or not row["fit_eligible"]:
        raise DomainError(409, "Spare requires the same cast palette, shape and accepted fit evidence")
    return row


def _conclusion(*, eligible, palette_match, silhouette_match, quick_fit,
                chest_direction, height_direction, case_failed, evidence_ok, evidence_bad):
    if case_failed:
        return "evidence_failed"
    if not (palette_match and silhouette_match):
        return "palette_shape_mismatch"
    if not quick_fit:
        return "quick_change_unmet"
    if not eligible:
        if chest_direction == "tight" or height_direction == "tight":
            return "too_tight"
        if chest_direction == "loose" or height_direction == "loose":
            return "too_loose"
        return "below_fit_threshold"
    if evidence_bad > 0 and evidence_ok == 0:
        return "wear_failure"
    if evidence_bad > 0:
        return "evidence_caution"
    if chest_direction == "tight" or height_direction == "tight":
        return "tight_risk"
    if chest_direction == "loose" or height_direction == "loose":
        return "loose_tolerable"
    return "exact_fit"


# Column order for the idempotent candidate upsert.
_RANK_COLUMNS = (
    "case_code", "outfit", "fit_vote", "gower_distance", "palette_match", "fit_eligible",
    "reference_hash", "ref_chest_mm", "ref_height_mm", "spare_chest_mm", "spare_height_mm",
    "chest_delta_mm", "height_delta_mm", "chest_direction", "height_direction",
    "size_basis", "measure_method", "direction_factor", "evidence_success",
    "evidence_failure", "conclusion",
)
_UPDATE_COLUMNS = [c for c in _RANK_COLUMNS if c not in ("case_code", "outfit")]


def compute_ranks(conn, code, row=None, *, voter=None, digest=None, history=None):
    """Compute (or recompute) the candidate list for one case and upsert it."""
    if row is None:
        row = incident_book.find(conn, code, lock=True)
    if row["state"] == "replaced":
        raise DomainError(409, "Signed stage list is frozen; late corrections cannot rewrite it")

    role = reg.cast_role(conn, row["role"])
    if history is None:
        history = conn.execute("SELECT * FROM trial_fittings ORDER BY ref LIMIT 300").fetchall()
    if voter is None or digest is None:
        voter, digest = gower_fit.fit(history)

    measured = mm.latest_map(conn)
    evidence_by_outfit = evidence.aggregate_by_outfit(conn)
    failed_here = evidence.case_failed_outfits(conn, code)
    ref = mm.case_reference_size(conn, row, role)
    candidates = available(conn)

    params: list[Any] = []
    value_groups: list[str] = []
    active_outfits: list[str] = []
    for far in candidates:
        far = dict(far)
        outfit_code = far["code"]
        active_outfits.append(outfit_code)
        size = mm.outfit_size(far, measured.get(outfit_code))
        chest_delta = size["chest_mm"] - ref["chest_mm"]
        height_delta = size["height_mm"] - ref["height_mm"]
        direction_factor, _view = mm.direction_factor(chest_delta, height_delta, far["stretch"])

        # Legacy Gower feature space: magnitude gaps in centimetre-equivalent
        # units so the historical integer-cm ranges stay meaningful, while mm
        # backfill adds sub-centimetre resolution.
        features = {
            "chest_gap": abs(chest_delta) / 10.0,
            "height_gap": abs(height_delta) / 10.0,
            "stretch": far["stretch"],
            "palette_match": role["palette"] == far["palette"],
            "silhouette_match": role["silhouette"] == far["silhouette"],
            "quick_fit": (not role["fast_change"]) or far["quick_release"],
        }
        learned, distance = voter(features)
        ev_ok, ev_bad = evidence_by_outfit.get(outfit_code, (0, 0))
        here_failed = outfit_code in failed_here
        confidence = mm.combine_confidence(learned, direction_factor, ev_ok, ev_bad, here_failed)

        palette_match = features["palette_match"]
        silhouette_match = features["silhouette_match"]
        quick_fit = features["quick_fit"]
        size_within_limits = (abs(chest_delta) <= mm.CHEST_LIMIT_MM
                              and abs(height_delta) <= mm.HEIGHT_LIMIT_MM)
        eligible = bool(palette_match and silhouette_match and quick_fit
                        and size_within_limits and learned >= 0.60 and not here_failed)
        chest_direction = mm.direction_of(chest_delta)
        height_direction = mm.direction_of(height_delta)
        basis_kinds = {ref["basis"], size["basis"]}
        if basis_kinds == {"mm-measured"}:
            size_basis = "mm-measured"
        elif "mm-measured" in basis_kinds:
            size_basis = "mixed-mm-label"
        else:
            size_basis = "cm-label"
        conclusion = _conclusion(
            eligible=eligible, palette_match=palette_match, silhouette_match=silhouette_match,
            quick_fit=quick_fit, chest_direction=chest_direction, height_direction=height_direction,
            case_failed=here_failed, evidence_ok=ev_ok, evidence_bad=ev_bad)

        values = (
            code, outfit_code, confidence, distance, palette_match, eligible, digest,
            ref["chest_mm"], ref["height_mm"], size["chest_mm"], size["height_mm"],
            chest_delta, height_delta, chest_direction, height_direction,
            size_basis, ref.get("method") or size.get("method"),
            direction_factor, ev_ok, ev_bad, conclusion,
        )
        value_groups.append("(" + ",".join(["%s"] * len(_RANK_COLUMNS)) + ")")
        params.extend(values)

    if value_groups:
        assign = ",".join(f"{col}=EXCLUDED.{col}" for col in _UPDATE_COLUMNS)
        sql = (
            "INSERT INTO backup_ranks (" + ",".join(_RANK_COLUMNS) + ") VALUES "
            + ",".join(value_groups)
            + f" ON CONFLICT (case_code,outfit) DO UPDATE SET {assign}"
        )
        conn.execute(sql, params)

    # Candidates that left the available racks (locked by another signed ticket,
    # sealed as custody, ...) keep their row for audit but can no longer pass.
    if active_outfits:
        conn.execute(
            "UPDATE backup_ranks SET fit_eligible=false, conclusion='inventory_unavailable' "
            "WHERE case_code=%s AND NOT (outfit = ANY(%s))",
            (code, active_outfits),
        )
    else:
        conn.execute(
            "UPDATE backup_ranks SET fit_eligible=false, conclusion='inventory_unavailable' "
            "WHERE case_code=%s", (code,))
    return results(conn, code)


def rank(conn, code):
    """Worker task entry: only a queued case may be advanced to ranked."""
    row = incident_book.find(conn, code, lock=True, state="queued")
    alternatives = compute_ranks(conn, code, row=row)
    conn.execute("UPDATE substitution_cases SET state='ranked' WHERE code=%s", (code,))
    return {"alternatives": alternatives}


def rank_many(conn, codes):
    """Synchronous batch ranking used by the continuous high-volume path."""
    summary = []
    history = conn.execute("SELECT * FROM trial_fittings ORDER BY ref LIMIT 300").fetchall()
    voter, digest = gower_fit.fit(history)
    for code in codes:
        row = incident_book.find(conn, code, lock=True)
        if row["state"] == "replaced":
            summary.append({"code": code, "skipped": "signed_frozen"})
            continue
        alternatives = compute_ranks(conn, code, row=row, voter=voter, digest=digest, history=history)
        conn.execute("UPDATE substitution_cases SET state='ranked' WHERE code=%s", (code,))
        summary.append({
            "code": code,
            "alternatives": len(alternatives),
            "eligible": sum(1 for a in alternatives if a["fit_eligible"]),
        })
    return summary
