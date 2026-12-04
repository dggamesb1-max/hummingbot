import sqlite3
from datetime import datetime, timedelta, timezone

db = "/opt/hummingbot-saas/data/saas.db"
con = sqlite3.connect(db)
con.row_factory = sqlite3.Row
u = con.execute(
    "SELECT id FROM users WHERE email=?",
    ("admin@hummingbot.netpay.giize.com",),
).fetchone()
print("admin", dict(u) if u else None)
if u:
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=365)
    con.execute(
        "INSERT INTO subscriptions(user_id,plan_id,starts_at,ends_at,status,created_at) VALUES (?,?,?,?,?,?)",
        (u["id"], "elite", now.isoformat(), end.isoformat(), "active", now.isoformat()),
    )
    con.commit()
    print("granted elite 365d")
con.close()
