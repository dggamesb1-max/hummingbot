"""Push SaaS sqlite snapshot to bak ingest (includes cex_credentials)."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import sqlite3
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import httpx

log = logging.getLogger("bak_push")

_DB_CANDIDATES = (
    Path("/app/data/saas.db"),
    Path("data/saas.db"),
)
_SAFE_SITE = re.compile(r"^[A-Za-z0-9._-]{1,60}$")


def _db_path() -> Path | None:
    for p in _DB_CANDIDATES:
        if p.is_file():
            return p
    env = (os.getenv("SAAS_DB_PATH") or "").strip()
    if env and Path(env).is_file():
        return Path(env)
    return None


def _snapshot_bytes(src: Path) -> bytes:
    fd, tmp_name = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        src_con = sqlite3.connect(str(src))
        try:
            dst_con = sqlite3.connect(str(tmp))
            try:
                src_con.backup(dst_con)
            finally:
                dst_con.close()
        finally:
            src_con.close()
        return tmp.read_bytes()
    finally:
        tmp.unlink(missing_ok=True)


def site_identity() -> tuple[str, str]:
    """Return (site_id, site_host) for bak indexing."""
    host = (os.getenv("BAK_SITE_HOST") or "").strip()
    if not host:
        public = (os.getenv("PUBLIC_BASE") or "").strip()
        if public:
            host = urlparse(public).hostname or ""
    if not host:
        host = "unknown"
    host = host.lower().strip(".")

    sid = (os.getenv("BAK_SITE_ID") or "").strip()
    if not sid:
        sid = host.split(".")[0] if host and host != "unknown" else "saas"
    sid = re.sub(r"[^A-Za-z0-9._-]", "-", sid)[:60] or "saas"
    if not _SAFE_SITE.match(sid):
        sid = "saas"
    return sid, host


async def push_to_bak(*, note: str = "") -> dict:
    token = (
        os.getenv("BAK_INGEST_TOKEN") or os.getenv("INGEST_TOKEN") or ""
    ).strip()
    url = (
        os.getenv("BAK_URL") or "https://hummingbotbak.netpay.giize.com/api/ingest"
    ).strip()
    if not token:
        return {"ok": False, "skipped": True, "error": "BAK_INGEST_TOKEN unset"}
    db_path = _db_path()
    if not db_path:
        return {"ok": False, "error": "saas.db missing"}
    site_id, site_host = site_identity()
    data = await asyncio.to_thread(_snapshot_bytes, db_path)
    note = (note or "saas-push").strip()[:200]
    async with httpx.AsyncClient(timeout=60.0) as client:
        r = await client.post(
            url,
            headers={"Authorization": f"Bearer {token}"},
            files={"file": (f"{site_id}.db", data, "application/octet-stream")},
            data={
                "note": note,
                "site_id": site_id,
                "site_host": site_host,
            },
        )
    if r.status_code != 200:
        return {"ok": False, "status": r.status_code, "body": r.text[:300]}
    try:
        body = r.json()
    except Exception:
        body = {"raw": r.text[:200]}
    out = {"ok": True, "site_id": site_id, "site_host": site_host}
    if isinstance(body, dict):
        out.update(body)
    else:
        out["body"] = body
    return out


def schedule_push(*, note: str = "") -> None:
    """Fire-and-forget from request handlers."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return

    async def _run():
        try:
            result = await push_to_bak(note=note)
            log.info("bak_push %s", result)
        except Exception as e:
            log.warning("bak_push failed: %s", e)

    loop.create_task(_run())
