"""Synthetic same-cast palette and corroborated fitter history."""
def seed(conn):
    conn.execute("INSERT INTO dress_calls(code,production) VALUES ('CALL-MAT','Maple room recital') ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO cast_roles(code,call,performer,palette,silhouette,chest_cm,height_cm,fast_change) "
                 "VALUES ('ROLE-SAGE','CALL-MAT','ACTOR-S6','INK-BLUE','LONG-COAT',89,167,true),"
                 "('ROLE-HERALD','CALL-MAT','ACTOR-J5','INK-BLUE','LONG-COAT',90,168,true) ON CONFLICT DO NOTHING")
    conn.execute(
        "INSERT INTO costume_stock(code,palette,silhouette,chest_cm,height_cm,stretch,quick_release) VALUES "
        "('COAT-OLD','INK-BLUE','LONG-COAT',89,167,3,true),('COAT-GOOD','INK-BLUE','LONG-COAT',90,168,3,true),"
        "('COAT-J5','INK-BLUE','LONG-COAT',90,168,3,true),"
        "('COAT-RED','BRICK-RED','LONG-COAT',90,168,3,true),('COAT-WIDE','INK-BLUE','LONG-COAT',114,182,1,false) "
        "ON CONFLICT DO NOTHING"
    )
    conn.execute(  "INSERT INTO current_wardrobe(role,outfit) VALUES "
                 "('ROLE-SAGE','COAT-OLD'),('ROLE-HERALD','COAT-J5') ON CONFLICT DO NOTHING")
    for i in range(22):
        accepted=i<11
        items=(i%4,i%5,2+i%3,True,True,True) if accepted else (11+i%9,10+i%10,i%2,i%3==0,i%4==0,i%5==0)
        conn.execute(
            "INSERT INTO trial_fittings(ref,chest_gap,height_gap,stretch,palette_match,silhouette_match,quick_fit,accepted) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",(f"TRIAL-{i+1:02}",*items,accepted),
        )
