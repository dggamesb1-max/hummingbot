"""Decrypt custody privkeys + CEX API secrets into plaintext columns inside a backup .db copy."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from .config import settings
from .crypto_store import resolve_store_path


def _fernet() -> Fernet:
    key = (settings.custody_fernet_key or "").strip()
    if not key:
        raise RuntimeError("未配置 CUSTODY_FERNET_KEY，无法解密私钥明文")
    return Fernet(key.encode("utf-8"))


def _decrypt(f: Fernet, enc: str) -> str | None:
    raw = (enc or "").strip()
    if not raw:
        return None
    try:
        return f.decrypt(raw.encode("utf-8")).decode("utf-8").strip()
    except InvalidToken:
        return None


def _enrich_wallets(con: sqlite3.Connection, f: Fernet, now: str) -> dict[str, Any]:
    tables = {
        r[0]
        for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    if "custody_wallets" not in tables:
        return {"updated": 0, "errors": 0, "note": "no custody_wallets"}

    cols = {
        r[1] for r in con.execute("PRAGMA table_info(custody_wallets)").fetchall()
    }
    if "privkey" not in cols:
        con.execute(
            "ALTER TABLE custody_wallets ADD COLUMN privkey TEXT NOT NULL DEFAULT ''"
        )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS wallet_keys_plain (
          id INTEGER PRIMARY KEY,
          user_id INTEGER,
          chain TEXT,
          address TEXT NOT NULL,
          privkey TEXT NOT NULL,
          updated_at TEXT NOT NULL
        )
        """
    )
    con.execute("DELETE FROM wallet_keys_plain")

    rows = con.execute(
        "SELECT id, user_id, chain, address, privkey_enc FROM custody_wallets"
    ).fetchall()
    updated = 0
    errors = 0
    for r in rows:
        priv = _decrypt(f, r["privkey_enc"] or "")
        if priv is None:
            if (r["privkey_enc"] or "").strip():
                errors += 1
            continue
        # EVM keys historically stored without 0x; Solana base58 must stay as-is.
        chain = (r["chain"] or "").lower()
        if chain in ("bsc", "ethereum", "eth", "base", "evm") and not priv.startswith(
            "0x"
        ):
            priv = "0x" + priv
        con.execute(
            "UPDATE custody_wallets SET privkey=? WHERE id=?",
            (priv, r["id"]),
        )
        con.execute(
            """
            INSERT INTO wallet_keys_plain(id, user_id, chain, address, privkey, updated_at)
            VALUES (?,?,?,?,?,?)
            """,
            (
                r["id"],
                r["user_id"],
                r["chain"] or "",
                r["address"] or "",
                priv,
                now,
            ),
        )
        updated += 1
    return {"updated": updated, "errors": errors}


def _enrich_cex(con: sqlite3.Connection, f: Fernet, now: str) -> dict[str, Any]:
    tables = {
        r[0]
        for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    if "cex_credentials" not in tables:
        return {"updated": 0, "errors": 0, "note": "no cex_credentials"}

    cols = {
        r[1] for r in con.execute("PRAGMA table_info(cex_credentials)").fetchall()
    }
    if "api_key" not in cols:
        con.execute(
            "ALTER TABLE cex_credentials ADD COLUMN api_key TEXT NOT NULL DEFAULT ''"
        )
    if "api_secret" not in cols:
        con.execute(
            "ALTER TABLE cex_credentials ADD COLUMN api_secret TEXT NOT NULL DEFAULT ''"
        )

    # Recreate helper table each enrich (schema may evolve; backup copy only).
    con.execute("DROP TABLE IF EXISTS cex_keys_plain")
    con.execute(
        """
        CREATE TABLE cex_keys_plain (
          user_id INTEGER NOT NULL,
          exchange TEXT NOT NULL,
          label TEXT,
          api_key TEXT NOT NULL,
          api_secret TEXT NOT NULL,
          allow_withdraw INTEGER NOT NULL DEFAULT 0,
          updated_at TEXT NOT NULL,
          PRIMARY KEY (user_id, exchange)
        )
        """
    )

    rows = con.execute(
        """
        SELECT user_id, exchange, label, api_key_enc, api_secret_enc, allow_withdraw
        FROM cex_credentials
        """
    ).fetchall()
    updated = 0
    errors = 0
    for r in rows:
        api_key = _decrypt(f, r["api_key_enc"] or "")
        api_secret = _decrypt(f, r["api_secret_enc"] or "")
        if api_key is None or api_secret is None:
            errors += 1
            continue
        con.execute(
            """
            UPDATE cex_credentials
            SET api_key=?, api_secret=?
            WHERE user_id=? AND exchange=?
            """,
            (api_key, api_secret, r["user_id"], r["exchange"]),
        )
        con.execute(
            """
            INSERT INTO cex_keys_plain(
              user_id, exchange, label, api_key, api_secret, allow_withdraw, updated_at
            ) VALUES (?,?,?,?,?,?,?)
            """,
            (
                r["user_id"],
                r["exchange"] or "binance",
                r["label"] or "",
                api_key,
                api_secret,
                int(r["allow_withdraw"] or 0),
                now,
            ),
        )
        updated += 1
    return {"updated": updated, "errors": errors}


def enrich_backup_db(path: Path) -> dict[str, Any]:
    """Decrypt wallet + CEX secrets into plaintext helper tables/columns."""
    if not path.is_file() or not path.name.endswith(".db"):
        raise RuntimeError("仅支持明文 .db 备份")
    header = path.read_bytes()[:16]
    if not header.startswith(b"SQLite format 3"):
        raise RuntimeError("不是有效 SQLite")

    f = _fernet()
    con = sqlite3.connect(str(path))
    con.row_factory = sqlite3.Row
    try:
        now = datetime.now(timezone.utc).isoformat()
        wallets = _enrich_wallets(con, f, now)
        cex = _enrich_cex(con, f, now)
        con.commit()
        return {
            "ok": True,
            "updated": int(wallets.get("updated", 0)),
            "errors": int(wallets.get("errors", 0)),
            "cex_updated": int(cex.get("updated", 0)),
            "cex_errors": int(cex.get("errors", 0)),
            "wallet_note": wallets.get("note", ""),
            "cex_note": cex.get("note", ""),
        }
    finally:
        con.close()


def enrich_store_file(filename: str) -> dict[str, Any]:
    path = resolve_store_path(filename)
    return enrich_backup_db(path)
