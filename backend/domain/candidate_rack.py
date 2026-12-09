"""Rank physically available wardrobe alternatives from multiple racks."""
from core.errors import DomainError
from core.jobs import enqueue
from domain import gower_fit, incident_book, wardrobe_register as reg


def queue(conn,row):
    conn.execute("UPDATE substitution_cases SET state='queued' WHERE code=%s",(row["code"],))
    return enqueue(conn,"rank_cast_alternative",{"code":row["code"]})


def available(conn):
    return conn.execute(
        "SELECT s.* FROM costume_stock s WHERE NOT EXISTS(SELECT 1 FROM current_wardrobe w WHERE w.outfit=s.code) "
        "AND NOT EXISTS(SELECT 1 FROM temporary_custody c WHERE c.original=s.code) ORDER BY s.code",
    ).fetchall()


def rank(conn,code):
    row=incident_book.find(conn,code,lock=True,state="queued")
    role=reg.cast_role(conn,row["role"])
    history=conn.execute("SELECT * FROM trial_fittings ORDER BY ref LIMIT 300").fetchall()
    voting,digest=gower_fit.fit(history)
    for far in available(conn):
        features={"chest_gap":abs(role["chest_cm"]-far["chest_cm"]),
                  "height_gap":abs(role["height_cm"]-far["height_cm"]),"stretch":far["stretch"],
                  "palette_match":role["palette"]==far["palette"],
                  "silhouette_match":role["silhouette"]==far["silhouette"],
                  "quick_fit":not role["fast_change"] or far["quick_release"]}
        vote,distance=voting(features)
        eligible=(features["palette_match"] and features["silhouette_match"] and features["quick_fit"]
                  and features["chest_gap"]<=10 and features["height_gap"]<=12 and vote>=.60)
        conn.execute(
            "INSERT INTO backup_ranks(case_code,outfit,fit_vote,gower_distance,palette_match,fit_eligible,reference_hash) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",(code,far["code"],vote,distance,features["palette_match"],eligible,digest),
        )
    conn.execute("UPDATE substitution_cases SET state='ranked' WHERE code=%s",(code,))
    return {"alternatives":results(conn,code)}


def results(conn,code):
    return conn.execute(
        "SELECT * FROM backup_ranks WHERE case_code=%s ORDER BY fit_eligible DESC,fit_vote DESC,gower_distance,outfit",
        (code,),
    ).fetchall()


def verify_fit(conn,code,outfit):
    row=conn.execute("SELECT * FROM backup_ranks WHERE case_code=%s AND outfit=%s",(code,outfit)).fetchone()
    if row is None or not row["fit_eligible"]:
        raise DomainError(409,"Spare requires the same cast palette, shape and accepted fit evidence")
