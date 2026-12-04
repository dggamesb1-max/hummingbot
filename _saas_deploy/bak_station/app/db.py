import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .config import DATA_DIR

DB_PATH = DATA_DIR / "bak_meta.db"


def utcnow():
    return datetime.now(timezone.utc)


@contextmanager
def db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init_db():
    with db() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS admins (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              email TEXT NOT NULL UNIQUE,
              password_hash TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit_logs (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              actor TEXT NOT NULL DEFAULT '',
              action TEXT NOT NULL,
              detail TEXT NOT NULL DEFAULT '',
              ip TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS backup_index (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              filename TEXT NOT NULL UNIQUE,
              size_bytes INTEGER NOT NULL DEFAULT 0,
              sha256 TEXT NOT NULL DEFAULT '',
              source TEXT NOT NULL DEFAULT 'ingest',
              note TEXT NOT NULL DEFAULT '',
              site_id TEXT NOT NULL DEFAULT '',
              site_host TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL
            );
            """
        )
        cols = {
            r[1] for r in con.execute("PRAGMA table_info(backup_index)").fetchall()
        }
        if "site_id" not in cols:
            con.execute(
                "ALTER TABLE backup_index ADD COLUMN site_id TEXT NOT NULL DEFAULT ''"
            )
        if "site_host" not in cols:
            con.execute(
                "ALTER TABLE backup_index ADD COLUMN site_host TEXT NOT NULL DEFAULT ''"
            )


def get_admin_by_email(email: str):
    with db() as con:
        return con.execute(
            "SELECT * FROM admins WHERE email=?", (email.strip().lower(),)
        ).fetchone()


def create_admin(email: str, password_hash: str):
    with db() as con:
        con.execute(
            "INSERT INTO admins(email, password_hash, created_at) VALUES (?,?,?)",
            (email.strip().lower(), password_hash, utcnow().isoformat()),
        )


def audit(actor: str, action: str, detail: str = "", ip: str = ""):
    with db() as con:
        con.execute(
            """
            INSERT INTO audit_logs(actor, action, detail, ip, created_at)
            VALUES (?,?,?,?,?)
            """,
            (actor[:120], action[:80], detail[:800], ip[:80], utcnow().isoformat()),
        )


def list_audit(limit: int = 50):
    with db() as con:
        return con.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


def upsert_backup_index(
    filename: str,
    size_bytes: int,
    sha256: str,
    source: str = "ingest",
    note: str = "",
    site_id: str = "",
    site_host: str = "",
):
    now = utcnow().isoformat()
    with db() as con:
        cur = con.execute(
            "SELECT id FROM backup_index WHERE filename=?", (filename,)
        ).fetchone()
        if cur:
            con.execute(
                """
                UPDATE backup_index
                SET size_bytes=?, sha256=?, source=?, note=?,
                    site_id=?, site_host=?, created_at=?
                WHERE filename=?
                """,
                (
                    size_bytes,
                    sha256,
                    source,
                    note[:200],
                    (site_id or "")[:80],
                    (site_host or "")[:200],
                    now,
                    filename,
                ),
            )
        else:
            con.execute(
                """
                INSERT INTO backup_index(
                  filename, size_bytes, sha256, source, note,
                  site_id, site_host, created_at
                )
                VALUES (?,?,?,?,?,?,?,?)
                """,
                (
                    filename,
                    size_bytes,
                    sha256,
                    source,
                    note[:200],
                    (site_id or "")[:80],
                    (site_host or "")[:200],
                    now,
                ),
            )


def list_backup_index(limit: int = 200):
    with db() as con:
        return con.execute(
            "SELECT * FROM backup_index ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


def list_site_options():
    """Distinct sites for filter dropdown."""
    with db() as con:
        rows = con.execute(
            """
            SELECT site_id, site_host, COUNT(*) AS n
            FROM backup_index
            WHERE TRIM(site_id) != '' OR TRIM(site_host) != ''
            GROUP BY site_id, site_host
            ORDER BY MAX(id) DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def get_backup_row(filename: str):
    with db() as con:
        return con.execute(
            "SELECT * FROM backup_index WHERE filename=?", (filename,)
        ).fetchone()


def delete_backup_index(filename: str):
    with db() as con:
        con.execute("SELECT 1")
        con.execute("DELETE FROM backup_index WHERE filename=?", (filename,))


def last_backup_row() -> Optional[sqlite3.Row]:
    with db() as con:
        return con.execute(
            "SELECT * FROM backup_index ORDER BY id DESC LIMIT 1"
        ).fetchone()
