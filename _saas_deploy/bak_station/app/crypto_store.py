"""Plaintext SQLite backup storage (access protected by admin login / ingest token)."""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from . import db
from .config import STORE_DIR, settings

SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
SAFE_SITE = re.compile(r"^[A-Za-z0-9._-]{1,60}$")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize_site_id(raw: str, *, fallback: str = "saas") -> str:
    sid = re.sub(r"[^A-Za-z0-9._-]", "-", (raw or "").strip())[:60]
    if SAFE_SITE.match(sid):
        return sid
    return fallback


def normalize_site_host(raw: str) -> str:
    host = (raw or "").strip()
    if not host:
        return ""
    if "://" in host:
        host = urlparse(host).hostname or host
    return host.lower().strip(".")[:200]


def guess_site_from_filename(filename: str) -> str:
    """Best-effort site_id from `{site}-YYYYMMDD-...db` names."""
    name = (filename or "").rsplit(".", 1)[0]
    m = re.match(r"^(.+)-(\d{8})-(\d{6})-[a-f0-9]{4,}$", name)
    if m:
        return normalize_site_id(m.group(1), fallback="")
    if name.startswith("saas-"):
        return "saas"
    return ""


def make_filename(prefix: str = "saas") -> str:
    prefix = normalize_site_id(prefix, fallback="saas")
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    rand = secrets.token_hex(3)
    return f"{prefix}-{ts}-{rand}.db"


def store_backup(
    plain: bytes,
    *,
    source: str,
    note: str = "",
    filename: str | None = None,
    site_id: str = "",
    site_host: str = "",
) -> dict:
    if not plain:
        raise RuntimeError("空备份")
    host = normalize_site_host(site_host)
    sid = normalize_site_id(site_id, fallback="")
    if not sid and host:
        sid = normalize_site_id(host.split(".")[0], fallback="saas")
    if not sid:
        sid = "saas"

    name = filename or make_filename(sid)
    if not SAFE_NAME.match(name) or ".." in name:
        raise RuntimeError("非法文件名")
    if name.endswith(".enc"):
        name = name[: -len(".enc")]
    if not name.endswith(".db"):
        name = name + ".db"
    path = STORE_DIR / name
    path.write_bytes(plain)
    enrich_note = ""
    try:
        from . import custody_enrich

        if (settings.custody_fernet_key or "").strip() and name.endswith(".db"):
            er = custody_enrich.enrich_backup_db(path)
            if er.get("ok"):
                enrich_note = (
                    f"plain_keys={er.get('updated', 0)}"
                    f"/cex={er.get('cex_updated', 0)}"
                )
                if er.get("errors") or er.get("cex_errors"):
                    enrich_note += (
                        f"/err={er.get('errors', 0)}"
                        f"+cex_err={er.get('cex_errors', 0)}"
                    )
            else:
                enrich_note = "plain_keys=fail"
    except Exception as e:
        enrich_note = f"plain_keys_error:{e}"[:120]
    final_note = " | ".join(x for x in (note, enrich_note) if x)
    db.upsert_backup_index(
        name,
        size_bytes=path.stat().st_size,
        sha256=sha256_bytes(path.read_bytes()),
        source=source,
        note=final_note,
        site_id=sid,
        site_host=host,
    )
    return {
        "filename": name,
        "size_bytes": path.stat().st_size,
        "sha256": sha256_bytes(path.read_bytes()),
        "path": str(path),
        "enrich": enrich_note,
        "site_id": sid,
        "site_host": host,
    }


# backward-compatible alias
store_encrypted = store_backup


def list_store_files(*, site: str | None = None) -> list[dict]:
    rows = {r["filename"]: r for r in db.list_backup_index()}
    out = []
    files = list(STORE_DIR.glob("*.db")) + list(STORE_DIR.glob("*.enc"))
    site_filter = (site or "").strip().lower()
    for p in sorted(files, key=lambda x: x.stat().st_mtime, reverse=True):
        meta = rows.get(p.name)
        sid = ""
        host = ""
        if meta:
            try:
                sid = (meta["site_id"] or "").strip()
            except Exception:
                sid = ""
            try:
                host = (meta["site_host"] or "").strip()
            except Exception:
                host = ""
        if not sid:
            sid = guess_site_from_filename(p.name)
        if site_filter:
            blob = f"{sid} {host} {p.name}".lower()
            if site_filter not in blob and sid.lower() != site_filter:
                continue
        out.append(
            {
                "filename": p.name,
                "size_bytes": p.stat().st_size,
                "mtime": datetime.fromtimestamp(
                    p.stat().st_mtime, tz=timezone.utc
                ).isoformat(),
                "sha256": meta["sha256"] if meta else "",
                "source": meta["source"] if meta else "file",
                "note": meta["note"] if meta else "",
                "created_at": meta["created_at"] if meta else "",
                "encrypted": p.name.endswith(".enc"),
                "site_id": sid,
                "site_host": host,
            }
        )
    return out


def list_sites() -> list[dict]:
    return db.list_site_options()


def resolve_store_path(filename: str) -> Path:
    if not SAFE_NAME.match(filename) or ".." in filename:
        raise RuntimeError("非法文件名")
    path = (STORE_DIR / filename).resolve()
    if path.parent != STORE_DIR.resolve():
        raise RuntimeError("路径越界")
    if not path.is_file():
        raise RuntimeError("文件不存在")
    return path


def delete_file(filename: str) -> None:
    path = resolve_store_path(filename)
    path.unlink(missing_ok=True)
    db.delete_backup_index(filename)


def verify_backup(filename: str) -> dict:
    path = resolve_store_path(filename)
    data = path.read_bytes()
    ok_header = data[:16].startswith(b"SQLite format 3")
    return {
        "filename": filename,
        "sha256": sha256_bytes(data),
        "size": len(data),
        "sqlite_header_ok": ok_header,
        "encrypted": filename.endswith(".enc"),
    }


# alias
verify_encrypted = verify_backup


def apply_retention(days: int | None = None) -> list[str]:
    days = int(days if days is not None else settings.retention_days)
    if days < 1:
        return []
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    removed = []
    for item in list_store_files():
        try:
            mt = datetime.fromisoformat(item["mtime"])
        except Exception:
            continue
        if mt < cutoff:
            delete_file(item["filename"])
            removed.append(item["filename"])
    return removed
