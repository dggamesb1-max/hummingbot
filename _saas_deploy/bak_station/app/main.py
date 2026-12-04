import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from fastapi import FastAPI, File, Form, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeSerializer
from passlib.context import CryptContext

from . import captcha as captcha_mod
from . import crypto_store, custody_enrich, db, sqlite_browser
from .config import STORE_DIR, settings

pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
app = FastAPI(title=settings.app_name)
BASE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")


def ser() -> URLSafeSerializer:
    return URLSafeSerializer(settings.session_secret, salt="hbot-bak")


def flash_set(resp: Response, message: str, kind: str = "info"):
    resp.set_cookie(
        "flash",
        quote(json.dumps({"message": message, "kind": kind}, ensure_ascii=False)),
        httponly=True,
        max_age=25,
        samesite="lax",
    )


def flash_pop(request: Request) -> Optional[dict[str, Any]]:
    raw = request.cookies.get("flash")
    if not raw:
        return None
    try:
        from urllib.parse import unquote

        return json.loads(unquote(raw))
    except Exception:
        return None


def set_session(resp: Response, email: str):
    token = ser().dumps({"email": email, "t": datetime.now(timezone.utc).isoformat()})
    resp.set_cookie("session", token, httponly=True, samesite="lax", max_age=86400 * 7)


def clear_session(resp: Response):
    resp.delete_cookie("session")


def get_admin(request: Request) -> Optional[dict]:
    raw = request.cookies.get("session")
    if not raw:
        return None
    try:
        data = ser().loads(raw)
        email = data.get("email")
        row = db.get_admin_by_email(email) if email else None
        return dict(row) if row else None
    except BadSignature:
        return None


def require_admin(request: Request):
    admin = get_admin(request)
    if not admin:
        return None, RedirectResponse("/login", status_code=302)
    return admin, None


def client_ip(request: Request) -> str:
    return (
        request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (request.client.host if request.client else "")
    )


def ctx(request: Request, **extra):
    return {
        "request": request,
        "app_name": settings.app_name,
        "admin": get_admin(request),
        "flash": flash_pop(request),
        "captcha_enabled": True,
        "retention_days": settings.retention_days,
        "year": datetime.now(timezone.utc).year,
        **extra,
    }


def html(request: Request, name: str, **extra):
    resp = templates.TemplateResponse(name, ctx(request, **extra))
    if request.cookies.get("flash"):
        resp.delete_cookie("flash")
    return resp


@app.on_event("startup")
async def on_startup():
    db.init_db()
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    if not settings.backup_blob_key.strip():
        print("WARNING: BACKUP_BLOB_KEY missing — generate and set in .env", flush=True)
    if not settings.ingest_token.strip():
        print("WARNING: INGEST_TOKEN missing", flush=True)
    if not db.get_admin_by_email(settings.admin_email):
        try:
            db.create_admin(settings.admin_email, pwd.hash(settings.admin_password))
            print(f"admin bootstrapped: {settings.admin_email}", flush=True)
        except Exception as e:
            print(f"admin bootstrap failed: {e}", flush=True)


@app.get("/health")
async def health():
    last = db.last_backup_row()
    return {
        "ok": True,
        "store": str(STORE_DIR),
        "backups": len(list(STORE_DIR.glob("*.db"))) + len(list(STORE_DIR.glob("*.enc"))),
        "last": last["filename"] if last else None,
        "blob_key_configured": bool(settings.backup_blob_key.strip()),
    }


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    if get_admin(request):
        return RedirectResponse("/dashboard", status_code=302)
    return RedirectResponse("/login", status_code=302)


def _login_page_with_captcha(
    request: Request,
    *,
    status_code: int = 200,
    flash_message: str | None = None,
    flash_kind: str = "error",
):
    code, token = captcha_mod.issue_code(settings.session_secret)
    svg = captcha_mod.render_svg(code)
    extra: dict[str, Any] = {
        "captcha_svg": svg,
        "captcha_enabled": True,
        "show_admin_hint": bool(settings.show_admin_hint),
        "admin_hint_email": settings.admin_email,
        "admin_hint_password": settings.admin_password,
    }
    if flash_message:
        extra["flash"] = {"message": flash_message, "kind": flash_kind}
    resp = templates.TemplateResponse(
        "login.html", ctx(request, **extra), status_code=status_code
    )
    if request.cookies.get("flash"):
        resp.delete_cookie("flash")
    resp.set_cookie(
        "captcha",
        token,
        httponly=True,
        samesite="lax",
        secure=True,
        max_age=600,
    )
    return resp


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if get_admin(request):
        return RedirectResponse("/dashboard", status_code=302)
    return _login_page_with_captcha(request)


@app.post("/login")
async def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    captcha: str = Form(""),
):
    ip = captcha_mod.client_ip(request)
    if captcha_mod.is_login_blocked(ip):
        return _login_page_with_captcha(
            request,
            status_code=429,
            flash_message="尝试过多，请 15 分钟后再试",
        )
    token = request.cookies.get("captcha") or ""
    if not captcha_mod.verify_token(settings.session_secret, token, captcha):
        captcha_mod.record_login_fail(ip)
        db.audit(email, "login_fail_captcha", ip=ip)
        return _login_page_with_captcha(
            request,
            status_code=400,
            flash_message="验证码错误或已过期",
        )
    row = db.get_admin_by_email(email)
    if not row or not pwd.verify(password, row["password_hash"]):
        captcha_mod.record_login_fail(ip)
        db.audit(email, "login_fail", ip=ip)
        left = captcha_mod.fail_remaining(ip)
        tip = f" · 还可试 {left} 次" if left else ""
        return _login_page_with_captcha(
            request,
            status_code=400,
            flash_message=f"邮箱或密码错误{tip}",
        )
    captcha_mod.clear_login_fails(ip)
    resp = RedirectResponse("/dashboard", status_code=302)
    set_session(resp, row["email"])
    resp.delete_cookie("captcha")
    db.audit(row["email"], "login_ok", ip=ip)
    flash_set(resp, "登录成功", "ok")
    return resp


@app.post("/logout")
async def logout(request: Request):
    admin = get_admin(request)
    resp = RedirectResponse("/login", status_code=302)
    if admin:
        db.audit(admin["email"], "logout", ip=client_ip(request))
    clear_session(resp)
    return resp


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    admin, redir = require_admin(request)
    if redir:
        return redir
    site = (request.query_params.get("site") or "").strip()
    files = crypto_store.list_store_files(site=site or None)
    return html(
        request,
        "dashboard.html",
        files=files,
        last=files[0] if files else None,
        audits=db.list_audit(30),
        blob_ready=bool(settings.backup_blob_key.strip()),
        ingest_ready=bool(settings.ingest_token.strip()),
        custody_key_ready=bool(settings.custody_fernet_key.strip()),
        site_filter=site,
        sites=crypto_store.list_sites(),
    )


@app.get("/db/{filename}", response_class=HTMLResponse)
async def db_explore(filename: str, request: Request):
    admin, redir = require_admin(request)
    if redir:
        return redir
    try:
        tables = sqlite_browser.list_tables(filename)
        integrity = sqlite_browser.integrity_check(filename)
        db.audit(admin["email"], "db_open", filename, ip=client_ip(request))
        return html(
            request,
            "db_browse.html",
            filename=filename,
            tables=tables,
            integrity=integrity,
            sql_result=None,
            sql_text="SELECT name FROM sqlite_master WHERE type='table' LIMIT 20;",
        )
    except Exception as e:
        resp = RedirectResponse("/dashboard", status_code=302)
        flash_set(resp, f"无法打开：{e}", "error")
        return resp


@app.get("/db/{filename}/table/{table}", response_class=HTMLResponse)
async def db_table(filename: str, table: str, request: Request, page: int = 1):
    admin, redir = require_admin(request)
    if redir:
        return redir
    try:
        info = sqlite_browser.browse_table(filename, table, page=page)
        schema = sqlite_browser.table_info(filename, table)
        db.audit(
            admin["email"],
            "db_table",
            f"{filename}.{table} p{page}",
            ip=client_ip(request),
        )
        return html(
            request,
            "db_table.html",
            filename=filename,
            schema=schema,
            **info,
        )
    except Exception as e:
        resp = RedirectResponse(f"/db/{filename}", status_code=302)
        flash_set(resp, f"读表失败：{e}", "error")
        return resp


@app.post("/db/{filename}/sql")
async def db_sql(
    filename: str,
    request: Request,
    sql: str = Form(...),
    allow_write: str = Form("0"),
):
    admin, redir = require_admin(request)
    if redir:
        return redir
    allow = allow_write in ("1", "on", "true", "yes")
    try:
        result = sqlite_browser.run_sql(filename, sql, allow_write=allow)
        db.audit(
            admin["email"],
            "db_sql_write" if result.get("write") else "db_sql",
            f"{filename}: {sql[:120]}",
            ip=client_ip(request),
        )
        tables = sqlite_browser.list_tables(filename)
        integrity = sqlite_browser.integrity_check(filename)
        return html(
            request,
            "db_browse.html",
            filename=filename,
            tables=tables,
            integrity=integrity,
            sql_result=result,
            sql_text=sql,
        )
    except Exception as e:
        resp = RedirectResponse(f"/db/{filename}", status_code=302)
        flash_set(resp, f"SQL 失败：{e}", "error")
        return resp


@app.post("/ops/retention")
async def ops_retention(request: Request):
    admin, redir = require_admin(request)
    if redir:
        return redir
    resp = RedirectResponse("/dashboard", status_code=302)
    try:
        removed = crypto_store.apply_retention()
        db.audit(
            admin["email"],
            "retention",
            f"removed={len(removed)}",
            ip=client_ip(request),
        )
        flash_set(resp, f"已按 {settings.retention_days} 天清理 {len(removed)} 个文件", "ok")
    except Exception as e:
        flash_set(resp, f"清理失败：{e}", "error")
    return resp


@app.post("/ops/enrich/{filename}")
async def ops_enrich(filename: str, request: Request):
    """Decrypt wallet + CEX secrets into plaintext helper tables."""
    admin, redir = require_admin(request)
    if redir:
        return redir
    resp = RedirectResponse("/dashboard", status_code=302)
    try:
        info = custody_enrich.enrich_store_file(filename)
        db.audit(
            admin["email"],
            "enrich_plain",
            f"{filename} wallets={info.get('updated')} cex={info.get('cex_updated')}",
            ip=client_ip(request),
        )
        flash_set(
            resp,
            (
                f"已写入明文 · {filename} · 钱包 {info.get('updated', 0)} 条"
                f" · CEX {info.get('cex_updated', 0)} 条"
                + (
                    f" · 失败钱包{info.get('errors', 0)}/CEX{info.get('cex_errors', 0)}"
                    if (info.get("errors") or info.get("cex_errors"))
                    else ""
                )
            ),
            "ok",
        )
    except Exception as e:
        flash_set(resp, f"解密写入失败：{e}", "error")
    return resp


@app.post("/ops/verify/{filename}")
async def ops_verify(filename: str, request: Request):
    admin, redir = require_admin(request)
    if redir:
        return redir
    resp = RedirectResponse("/dashboard", status_code=302)
    try:
        info = crypto_store.verify_backup(filename)
        db.audit(
            admin["email"],
            "verify",
            f"{filename} sqlite={info['sqlite_header_ok']}",
            ip=client_ip(request),
        )
        flash_set(
            resp,
            f"校验 {filename} · SQLite头={'OK' if info['sqlite_header_ok'] else '异常'} · size={info.get('size') or info.get('plain_size')}B",
            "ok" if info["sqlite_header_ok"] else "error",
        )
    except Exception as e:
        flash_set(resp, f"校验失败：{e}", "error")
    return resp


@app.get("/ops/download/{filename}")
async def ops_download(filename: str, request: Request):
    admin, redir = require_admin(request)
    if redir:
        return redir
    try:
        path = crypto_store.resolve_store_path(filename)
    except Exception:
        return RedirectResponse("/dashboard", status_code=302)
    db.audit(admin["email"], "download", filename, ip=client_ip(request))
    return FileResponse(
        path,
        filename=filename,
        media_type="application/octet-stream",
    )


@app.post("/ops/delete/{filename}")
async def ops_delete(filename: str, request: Request):
    admin, redir = require_admin(request)
    if redir:
        return redir
    resp = RedirectResponse("/dashboard", status_code=302)
    try:
        crypto_store.delete_file(filename)
        db.audit(admin["email"], "delete", filename, ip=client_ip(request))
        flash_set(resp, f"已删除 {filename}", "ok")
    except Exception as e:
        flash_set(resp, f"删除失败：{e}", "error")
    return resp


@app.post("/ops/upload")
async def ops_upload(
    request: Request,
    file: UploadFile = File(...),
    site_id: str = Form(""),
    site_host: str = Form(""),
):
    """Admin manual upload of plaintext sqlite (stored as-is)."""
    admin, redir = require_admin(request)
    if redir:
        return redir
    resp = RedirectResponse("/dashboard", status_code=302)
    try:
        data = await file.read()
        if len(data) > 200 * 1024 * 1024:
            raise RuntimeError("文件过大（>200MB）")
        info = crypto_store.store_backup(
            data,
            source="admin_upload",
            note=file.filename or "",
            site_id=site_id,
            site_host=site_host,
        )
        db.audit(
            admin["email"],
            "upload",
            f"{info['filename']} site={info.get('site_id')}",
            ip=client_ip(request),
        )
        flash_set(resp, f"已入库 {info['filename']}", "ok")
    except Exception as e:
        flash_set(resp, f"上传失败：{e}", "error")
    return resp


def _check_ingest_auth(request: Request) -> bool:
    token = settings.ingest_token.strip()
    if not token:
        return False
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return secrets.compare_digest(auth[7:].strip(), token)
    hdr = request.headers.get("x-backup-token") or ""
    return secrets.compare_digest(hdr.strip(), token)


@app.post("/api/ingest")
async def api_ingest(
    request: Request,
    file: UploadFile = File(...),
    note: str = Form(""),
    site_id: str = Form(""),
    site_host: str = Form(""),
):
    """Machine push from SaaS host. Body = plaintext sqlite dump; stored as plaintext .db."""
    if not _check_ingest_auth(request):
        return Response("unauthorized", status_code=401)
    try:
        data = await file.read()
        if len(data) > 200 * 1024 * 1024:
            return Response("too large", status_code=413)
        if not data.startswith(b"SQLite format 3"):
            note = (note + " | warn:non-sqlite-header").strip(" |")
        info = crypto_store.store_backup(
            data,
            source="ingest",
            note=note or (file.filename or ""),
            site_id=site_id,
            site_host=site_host,
        )
        db.audit(
            "ingest",
            "ingest_ok",
            f"{info['filename']} · {info.get('site_host') or info.get('site_id')}",
            ip=client_ip(request),
        )
        try:
            crypto_store.apply_retention()
        except Exception:
            pass
        return {
            "ok": True,
            **{
                k: info[k]
                for k in (
                    "filename",
                    "size_bytes",
                    "sha256",
                    "site_id",
                    "site_host",
                )
            },
        }
    except Exception as e:
        db.audit("ingest", "ingest_fail", str(e)[:200], ip=client_ip(request))
        return Response(str(e), status_code=500)
