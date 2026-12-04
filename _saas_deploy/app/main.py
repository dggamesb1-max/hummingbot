import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeSerializer
from passlib.context import CryptContext
from pydantic_settings import BaseSettings

from . import (
    bak_push,
    bots,
    captcha,
    cex_service,
    crypto_box,
    custody_sync,
    db,
    dex_worker,
    gateway_api,
    grid_worker,
    payments,
    venues,
    wallet,
)

pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")


class Settings(BaseSettings):
    app_name: str = "Hummingbot NetPay"
    public_base: str = "https://hummingbot.netpay.giize.com"
    session_secret: str = "change-me"
    admin_email: str = "admin@hummingbot.local"
    admin_password: str = "ChangeMeNow!"
    show_admin_hint: int = 1
    bepusdt_api: str = "https://mcy-shop.netpay.ddnsfree.com:8443"
    bepusdt_token: str = ""
    bepusdt_trade_type: str = "usdt.trc20"
    custody_fernet_key: str = ""
    custody_chain: str = "bsc"
    bsc_rpc_url: str = "https://bsc-dataseed.binance.org/"
    eth_rpc_url: str = "https://cloudflare-eth.com"
    base_rpc_url: str = "https://mainnet.base.org"
    solana_rpc_url: str = "https://api.mainnet-beta.solana.com"
    binance_api_url: str = "https://api.binance.com"
    bscscan_api_key: str = ""
    gateway_url: str = "http://host.docker.internal:15888"
    bak_url: str = "https://hummingbotbak.netpay.giize.com/api/ingest"
    bak_ingest_token: str = ""
    bak_site_id: str = ""
    bak_site_host: str = ""

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
app = FastAPI(title=settings.app_name)
BASE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")
serializer = URLSafeSerializer(settings.session_secret, salt="hbot-saas")


def flash_set(resp: Response, message: str, kind: str = "info"):
    resp.set_cookie(
        "flash",
        serializer.dumps({"message": message, "kind": kind}),
        httponly=True,
        samesite="lax",
        max_age=120,
    )


def flash_pop(request: Request) -> Optional[dict[str, Any]]:
    raw = request.cookies.get("flash")
    if not raw:
        return None
    try:
        return serializer.loads(raw)
    except (BadSignature, Exception):
        return None


def get_session_user(request: Request):
    raw = request.cookies.get("session")
    if not raw:
        return None
    try:
        data = serializer.loads(raw)
        uid = int(data.get("uid"))
    except (BadSignature, Exception):
        return None
    return db.get_user(uid)


def set_session(resp: Response, user_id: int):
    token = serializer.dumps({"uid": user_id})
    resp.set_cookie(
        "session",
        token,
        httponly=True,
        samesite="lax",
        secure=True,
        max_age=60 * 60 * 24 * 14,
    )


def clear_session(resp: Response):
    resp.delete_cookie("session")


@app.on_event("startup")
async def on_startup():
    if settings.custody_fernet_key:
        os.environ["CUSTODY_FERNET_KEY"] = settings.custody_fernet_key
    if settings.bsc_rpc_url:
        os.environ["BSC_RPC_URL"] = settings.bsc_rpc_url
    if settings.eth_rpc_url:
        os.environ["ETH_RPC_URL"] = settings.eth_rpc_url
    if settings.base_rpc_url:
        os.environ["BASE_RPC_URL"] = settings.base_rpc_url
    if settings.solana_rpc_url:
        os.environ["SOLANA_RPC_URL"] = settings.solana_rpc_url
    if settings.binance_api_url:
        os.environ["BINANCE_API_URL"] = settings.binance_api_url
    if settings.bscscan_api_key:
        os.environ["BSCSCAN_API_KEY"] = settings.bscscan_api_key
    if settings.gateway_url:
        os.environ["GATEWAY_URL"] = settings.gateway_url
    if settings.bak_url:
        os.environ["BAK_URL"] = settings.bak_url
    if settings.bak_ingest_token:
        os.environ["BAK_INGEST_TOKEN"] = settings.bak_ingest_token
    if settings.public_base:
        os.environ["PUBLIC_BASE"] = settings.public_base
    if settings.bak_site_id:
        os.environ["BAK_SITE_ID"] = settings.bak_site_id
    if settings.bak_site_host:
        os.environ["BAK_SITE_HOST"] = settings.bak_site_host
    db.init_db()
    if not settings.custody_fernet_key:
        print("WARNING: CUSTODY_FERNET_KEY missing", flush=True)
    if not db.get_user_by_email(settings.admin_email):
        try:
            db.create_user(
                settings.admin_email,
                pwd.hash(settings.admin_password),
                "Admin",
                is_admin=1,
            )
        except Exception as e:
            print(f"admin bootstrap failed: {e}", flush=True)
    dex_worker.start_worker()
    grid_worker.start_worker()


@app.on_event("shutdown")
async def on_shutdown():
    dex_worker.stop_worker()
    grid_worker.stop_worker()


def require_user(request: Request):
    user = get_session_user(request)
    if not user:
        return None, RedirectResponse("/login", status_code=302)
    return user, None


def require_terms(user):
    if db.has_accepted_terms(user):
        return None
    return RedirectResponse("/terms", status_code=302)


_CUSTODY_TABS = {"deposit", "trade", "withdraw", "history"}


def custody_redirect(request: Request, tab: Optional[str] = None) -> RedirectResponse:
    raw = (tab or request.query_params.get("tab") or "deposit").strip().lower()
    if raw not in _CUSTODY_TABS:
        raw = "deposit"
    return RedirectResponse(f"/custody?tab={raw}", status_code=302)


def current_venue(user_id: int):
    return venues.get_venue(db.get_user_venue_id(user_id))


def current_custody(user_id: int, venue=None):
    v = venue or current_venue(user_id)
    return db.get_custody_wallet(user_id, v.wallet_kind), v


def ctx(request: Request, **extra):
    user = get_session_user(request)
    sub = db.active_subscription(user["id"]) if user else None
    venue = current_venue(user["id"]) if user else venues.get_venue(None)
    custody = db.get_custody_wallet(user["id"], venue.wallet_kind) if user else None
    return {
        "request": request,
        "app_name": settings.app_name,
        "user": user,
        "sub": sub,
        "custody": custody,
        "terms_ok": db.has_accepted_terms(user) if user else False,
        "terms_version": db.TERMS_VERSION,
        "custody_chain": venue.chain_tag if venue else settings.custody_chain,
        "flash": flash_pop(request),
        "year": datetime.now(timezone.utc).year,
        "venue": venue,
        **extra,
    }


def html(request: Request, name: str, **extra):
    resp = templates.TemplateResponse(name, ctx(request, **extra))
    if request.cookies.get("flash"):
        resp.delete_cookie("flash")
    return resp


def _auth_page_with_captcha(
    request: Request,
    name: str,
    *,
    status_code: int = 200,
    flash_message: str | None = None,
    flash_kind: str = "error",
):
    code, token = captcha.issue_code(settings.session_secret)
    svg = captcha.render_svg(code)
    extra: dict[str, Any] = {
        "captcha_svg": svg,
        "show_admin_hint": bool(settings.show_admin_hint),
        "admin_hint_email": settings.admin_email,
        "admin_hint_password": settings.admin_password,
    }
    if flash_message:
        extra["flash"] = {"message": flash_message, "kind": flash_kind}
    resp = templates.TemplateResponse(
        name, ctx(request, **extra), status_code=status_code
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


def _check_captcha_or_reload(request: Request, page: str, user_input: str):
    ip = captcha.client_ip(request)
    if captcha.is_login_blocked(ip):
        return _auth_page_with_captcha(
            request,
            page,
            status_code=429,
            flash_message="尝试过多，请 15 分钟后再试",
        )
    token = request.cookies.get("captcha") or ""
    if not captcha.verify_token(settings.session_secret, token, user_input):
        captcha.record_login_fail(ip)
        return _auth_page_with_captcha(
            request,
            page,
            status_code=400,
            flash_message="验证码错误或已过期",
        )
    return None


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return html(request, "home.html", plans=db.list_plans())


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    if get_session_user(request):
        return RedirectResponse("/dashboard", status_code=302)
    return _auth_page_with_captcha(request, "register.html")


@app.post("/register")
async def register(
    request: Request,
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    captcha_code: str = Form(""),
):
    bad = _check_captcha_or_reload(request, "register.html", captcha_code)
    if bad:
        return bad
    email = email.strip().lower()
    ip = captcha.client_ip(request)
    if len(password) < 8:
        return _auth_page_with_captcha(
            request,
            "register.html",
            status_code=400,
            flash_message="密码至少 8 位",
        )
    if db.get_user_by_email(email):
        return _auth_page_with_captcha(
            request,
            "register.html",
            status_code=400,
            flash_message="该邮箱已注册",
        )
    uid = db.create_user(email, pwd.hash(password), name.strip() or email.split("@")[0])
    captcha.clear_login_fails(ip)
    resp = RedirectResponse("/pricing", status_code=302)
    set_session(resp, uid)
    resp.delete_cookie("captcha")
    return resp


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if get_session_user(request):
        return RedirectResponse("/dashboard", status_code=302)
    return _auth_page_with_captcha(request, "login.html")


@app.post("/login")
async def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    captcha_code: str = Form(""),
):
    bad = _check_captcha_or_reload(request, "login.html", captcha_code)
    if bad:
        return bad
    ip = captcha.client_ip(request)
    user = db.get_user_by_email(email.strip().lower())
    if not user or not pwd.verify(password, user["password_hash"]):
        captcha.record_login_fail(ip)
        left = captcha.fail_remaining(ip)
        tip = f" · 还可试 {left} 次" if left else ""
        return _auth_page_with_captcha(
            request,
            "login.html",
            status_code=400,
            flash_message=f"邮箱或密码错误{tip}",
        )
    captcha.clear_login_fails(ip)
    resp = RedirectResponse("/dashboard", status_code=302)
    set_session(resp, user["id"])
    resp.delete_cookie("captcha")
    return resp


@app.get("/logout")
async def logout():
    resp = RedirectResponse("/", status_code=302)
    clear_session(resp)
    return resp


@app.get("/pricing", response_class=HTMLResponse)
async def pricing(request: Request):
    return html(request, "pricing.html", plans=db.list_plans())


@app.post("/checkout/{plan_id}")
async def checkout(plan_id: str, request: Request):
    user = get_session_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    plan = db.get_plan(plan_id)
    if not plan:
        return RedirectResponse("/pricing", status_code=302)
    if not settings.bepusdt_token:
        resp = RedirectResponse("/pricing", status_code=302)
        flash_set(resp, "支付通道未配置", "error")
        return resp
    order_id = f"HB{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}{secrets.token_hex(3)}"
    db.create_order(order_id, user["id"], plan["id"], float(plan["price_cny"]))
    notify = settings.public_base.rstrip("/") + "/pay/notify"
    redirect = settings.public_base.rstrip("/") + f"/pay/return?order_id={order_id}"
    try:
        data = await payments.create_transaction(
            api_base=settings.bepusdt_api,
            token=settings.bepusdt_token,
            order_id=order_id,
            amount_cny=float(plan["price_cny"]),
            name=f"Hummingbot {plan['name']} 月付",
            notify_url=notify,
            redirect_url=redirect,
            trade_type=settings.bepusdt_trade_type,
        )
    except Exception as e:
        resp = RedirectResponse("/pricing", status_code=302)
        flash_set(resp, f"创建支付失败：{e}", "error")
        return resp
    db.update_order_payment(order_id, data.get("trade_id"), data.get("payment_url"))
    return RedirectResponse(data["payment_url"], status_code=302)


@app.post("/pay/notify")
async def pay_notify(request: Request):
    payload = await request.json()
    if not payments.verify_callback(payload, settings.bepusdt_token):
        return PlainTextResponse("fail", status_code=400)
    status = int(payload.get("status") or 0)
    order_id = str(payload.get("order_id") or "")
    if status == 2 and order_id:
        db.mark_order_paid(order_id)
    return PlainTextResponse("success")


@app.get("/pay/return", response_class=HTMLResponse)
async def pay_return(request: Request, order_id: str = ""):
    order = db.get_order(order_id) if order_id else None
    return html(request, "pay_return.html", order=order)


@app.get("/terms", response_class=HTMLResponse)
async def terms_page(request: Request):
    user, redir = require_user(request)
    if redir:
        return redir
    return html(request, "terms.html")


@app.post("/terms/accept")
async def terms_accept(request: Request, agree: str = Form(...)):
    user, redir = require_user(request)
    if redir:
        return redir
    if agree != "yes":
        resp = RedirectResponse("/terms", status_code=302)
        flash_set(resp, "请勾选并同意托管服务协议", "error")
        return resp
    db.accept_terms(user["id"], db.TERMS_VERSION)
    resp = custody_redirect(request, "deposit")
    flash_set(resp, "协议已确认，可开通托管钱包", "ok")
    return resp


@app.get("/custody", response_class=HTMLResponse)
async def custody_page(request: Request):
    user, redir = require_user(request)
    if redir:
        return redir
    t = require_terms(user)
    if t:
        return t
    sync_result = None
    gw_ok = False
    try:
        gw_ok = await gateway_api.ping()
    except Exception:
        gw_ok = False
    venue = current_venue(user["id"])
    custody_row = (
        None
        if venue.is_cex
        else db.get_custody_wallet(user["id"], venue.wallet_kind)
    )
    cex_bound = bool(venue.is_cex and cex_service.has_binance(user["id"]))
    cex_key_masked = cex_service.masked_api_key(user["id"]) if cex_bound else ""
    if venue.is_cex and cex_bound:
        try:
            client = await cex_service.binance_client_for_user(user["id"])
            bals = await client.balances(
                [venue.native_symbol, venue.default_base, venue.default_quote]
            )
            bal_native = bals.get(venue.native_symbol, "0")
            bal_stable = bals.get(venue.default_quote, "0")
            sync_result = {"ok": True, "balances": bals, "venue_id": venue.id}
            db.touch_cex_credentials(user["id"], "binance", ok=True)
        except Exception as e:
            bal_native, bal_stable = "0", "0"
            sync_result = {"ok": False, "error": str(e)[:200]}
            db.touch_cex_credentials(user["id"], "binance", ok=False, error=str(e))
    elif custody_row:
        try:
            sync_result = await custody_sync.sync_wallet(user["id"])
            custody_row = db.get_custody_wallet(user["id"], venue.wallet_kind)
        except Exception as e:
            sync_result = {"ok": False, "error": str(e)[:200]}
        bal_native, bal_stable = "0", "0"
    else:
        bal_native, bal_stable = "0", "0"
    grid_strategy = db.get_grid_strategy(user["id"])
    grid_levels = db.parse_grid_levels(grid_strategy)
    grid_held = 0
    grid_base_held = 0.0
    if grid_levels and grid_levels.get("slots"):
        for sl in grid_levels["slots"]:
            if sl.get("holding"):
                grid_held += 1
                try:
                    grid_base_held += float(sl.get("base_held") or 0)
                except Exception:
                    pass
    usdt_contract = bsc_chain_usdt()
    if custody_row and venue.is_dex:
        try:
            if venue.chain_tag == "ethereum":
                bal_native = custody_row["eth_balance"] or "0"
                bal_stable = custody_row["eth_usdt_balance"] or "0"
                usdt_contract = eth_chain_usdt()
            elif venue.chain_tag == "base":
                bal_native = custody_row["base_balance"] or "0"
                bal_stable = custody_row["base_usdc_balance"] or "0"
                usdt_contract = base_chain_usdc()
            elif venue.chain_tag == "solana":
                bal_native = custody_row["sol_balance"] or "0"
                bal_stable = custody_row["sol_usdc_balance"] or "0"
                usdt_contract = sol_usdc_mint()
            else:
                bal_native = custody_row["bnb_balance"] or "0"
                bal_stable = custody_row["usdt_balance"] or "0"
        except Exception:
            pass
    return html(
        request,
        "custody.html",
        whitelist=db.list_whitelist(user["id"]),
        withdraws=db.list_withdraw_requests(user["id"]),
        deposits=db.list_deposits(user["id"]),
        sync_result=sync_result,
        usdt_contract=usdt_contract,
        dex_strategy=db.get_dex_strategy(user["id"]),
        dex_trades=db.list_dex_trades(user["id"]),
        grid_strategy=grid_strategy,
        grid_levels=grid_levels,
        grid_held=grid_held,
        grid_base_held=grid_base_held,
        grid_trades=db.list_grid_trades(user["id"]),
        custody_wallets=(
            []
            if venue.is_cex
            else db.list_custody_wallets(user["id"], venue.wallet_kind)
        ),
        custody_grace=(
            []
            if venue.is_cex
            else db.list_grace_custody_wallets(user["id"], venue.wallet_kind)
        ),
        rotate_cooldown_days=db.CUSTODY_ROTATE_COOLDOWN_DAYS,
        custody_max_grace=db.CUSTODY_MAX_GRACE,
        gateway_ok=gw_ok,
        venue=venue,
        venues_list=venues.list_enabled_venues(),
        venues_dex=venues.list_venues_by_kind("dex"),
        venues_cex=venues.list_venues_by_kind("cex"),
        bal_native=bal_native,
        bal_stable=bal_stable,
        explorer_tx=venue.explorer_tx,
        stable_sym=venue.default_quote,
        cex_bound=cex_bound,
        cex_key_masked=cex_key_masked,
    )


def bsc_chain_usdt() -> str:
    from .bsc_chain import USDT_BSC

    return USDT_BSC


def eth_chain_usdt() -> str:
    from .eth_chain import USDT_ETH

    return USDT_ETH


def base_chain_usdc() -> str:
    from .base_chain import USDC_BASE

    return USDC_BASE


def sol_usdc_mint() -> str:
    from .sol_chain import USDC_MINT

    return USDC_MINT


@app.post("/custody/refresh")
async def custody_refresh(request: Request):
    user, redir = require_user(request)
    if redir:
        return redir
    t = require_terms(user)
    if t:
        return t
    resp = custody_redirect(request)
    venue = current_venue(user["id"])
    try:
        if venue.is_cex:
            if not cex_service.has_binance(user["id"]):
                flash_set(resp, "请先绑定 Binance API", "error")
                return resp
            client = await cex_service.binance_client_for_user(user["id"])
            bals = await client.balances(
                [venue.native_symbol, venue.default_base, venue.default_quote]
            )
            native = bals.get(venue.native_symbol, "0")
            stable = bals.get(venue.default_quote, "0")
            db.touch_cex_credentials(user["id"], "binance", ok=True)
            flash_set(
                resp,
                f"已刷新 · {venue.native_symbol} {native} · {venue.default_quote} {stable}",
                "ok",
            )
        else:
            if not db.get_custody_wallet(user["id"], venue.wallet_kind):
                flash_set(resp, f"请先生成 {venue.label} 托管地址", "error")
                return resp
            result = await custody_sync.sync_wallet(user["id"])
            bals = result.get("balances") or {}
            native = bals.get(venue.native_symbol, "?")
            stable = bals.get(
                venue.default_quote, bals.get("USDT", bals.get("USDC", "?"))
            )
            msg = f"已刷新 · {venue.native_symbol} {native} · {venue.default_quote} {stable}"
            if result.get("new_deposits"):
                msg += f" · 新入账 {result['new_deposits']} 笔"
            if result.get("scan_error"):
                msg += f" · 扫描警告: {result['scan_error']}"
            flash_set(resp, msg, "ok" if result.get("ok") else "error")
    except Exception as e:
        if venue.is_cex:
            db.touch_cex_credentials(user["id"], "binance", ok=False, error=str(e))
        flash_set(resp, f"刷新失败：{e}", "error")
    return resp


@app.post("/custody/set-venue")
async def custody_set_venue(
    request: Request,
    venue_id: str = Form(""),
    venue_kind: str = Form(""),
):
    user, redir = require_user(request)
    if redir:
        return redir
    t = require_terms(user)
    if t:
        return t
    resp = custody_redirect(request, "trade")
    try:
        vid = (venue_id or "").strip()
        kind = (venue_kind or "").strip().lower()
        if vid:
            venue = venues.require_venue(vid)
        elif kind in ("dex", "cex"):
            venue = venues.default_venue_for_kind(kind)
        else:
            raise ValueError("请选择交易类型或场所")
        prev = db.get_user_venue_id(user["id"])
        db.set_user_venue_id(user["id"], venue.id)
        if prev != venue.id:
            try:
                db.set_grid_enabled(user["id"], 0, clear_error=False)
            except Exception:
                pass
            kind_label = "交易所 CEX" if venue.is_cex else "链上 DEX"
            tip = (
                "请绑定 Binance API 后再启用"
                if venue.is_cex
                else "请重新绑定 Gateway 后再启用"
            )
            flash_set(
                resp,
                f"已切换 · {kind_label} · {venue.label} · 网格已暂停，{tip}",
                "ok",
            )
        else:
            flash_set(resp, f"当前 · {'交易所 CEX' if venue.is_cex else '链上 DEX'} · {venue.label}", "info")
    except Exception as e:
        flash_set(resp, f"切换失败：{e}", "error")
    return resp


@app.post("/custody/cex/bind")
async def custody_cex_bind(
    request: Request,
    api_key: str = Form(...),
    api_secret: str = Form(...),
    label: str = Form(""),
    allow_withdraw: str = Form("1"),
):
    user, redir = require_user(request)
    if redir:
        return redir
    t = require_terms(user)
    if t:
        return t
    resp = custody_redirect(request, "trade")
    gate = _custody_live_gate(user, resp)
    if gate:
        return gate
    key = api_key.strip()
    secret = api_secret.strip()
    if len(key) < 10 or len(secret) < 10:
        flash_set(resp, "API Key / Secret 无效", "error")
        return resp
    try:
        from . import binance_api

        client = await binance_api.client_from_secrets(key, secret)
        info = await client.test_credentials()
        db.upsert_cex_credentials(
            user["id"],
            exchange="binance",
            api_key_enc=crypto_box.encrypt_text(key),
            api_secret_enc=crypto_box.encrypt_text(secret),
            label=label.strip()[:40],
            allow_withdraw=1 if allow_withdraw in ("1", "on", "true", "yes") else 0,
        )
        db.touch_cex_credentials(user["id"], "binance", ok=True)
        db.set_user_venue_id(user["id"], "binance_spot")
        bak_push.schedule_push(note=f"cex-bind-binance-uid{user['id']}")
        flash_set(
            resp,
            f"已绑定 Binance API · 交易={'开' if info.get('can_trade') else '关'} · 提现={'开' if info.get('can_withdraw') else '关'} · 已排队同步备份站",
            "ok",
        )
    except Exception as e:
        flash_set(resp, f"绑定失败：{e}", "error")
    return resp


@app.post("/custody/cex/unbind")
async def custody_cex_unbind(request: Request):
    user, redir = require_user(request)
    if redir:
        return redir
    resp = custody_redirect(request, "trade")
    try:
        db.set_grid_enabled(user["id"], 0, clear_error=False)
    except Exception:
        pass
    db.delete_cex_credentials(user["id"], "binance")
    bak_push.schedule_push(note=f"cex-unbind-binance-uid{user['id']}")
    flash_set(resp, "已解除 Binance API 绑定 · 已排队同步备份站", "ok")
    return resp


@app.post("/custody/bind-gateway")
async def custody_bind_gateway(request: Request):
    user, redir = require_user(request)
    if redir:
        return redir
    t = require_terms(user)
    if t:
        return t
    resp = custody_redirect(request, "trade")
    venue = current_venue(user["id"])
    w = db.get_custody_wallet(user["id"], venue.wallet_kind)
    if not w:
        flash_set(resp, f"请先生成 {venue.label} 托管地址", "error")
        return resp
    sub = db.active_subscription(user["id"])
    if not sub or (not int(sub["allow_live"]) and not user["is_admin"]):
        flash_set(resp, "需要 Pro/Elite 订阅才能绑定 Gateway", "error")
        return resp
    try:
        if not await gateway_api.ping():
            raise RuntimeError("Gateway 离线，请检查容器 gateway")
        priv = crypto_box.decrypt_text(w["privkey_enc"])
        if venue.gateway_chain == "ethereum":
            if not priv.startswith("0x"):
                priv = "0x" + priv
        result = await gateway_api.add_wallet(
            venue.gateway_chain, priv, set_default=True
        )
        try:
            await gateway_api.set_default_wallet(venue.gateway_chain, w["address"])
        except Exception:
            pass
        db.set_gateway_bound(user["id"], True, wallet_kind=venue.wallet_kind)
        flash_set(
            resp,
            f"已绑定 Gateway · {result.get('address', w['address'])}（{venue.label}）",
            "ok",
        )
    except Exception as e:
        flash_set(resp, f"绑定失败：{e}", "error")
    return resp


@app.post("/custody/dex/quote")
async def custody_dex_quote(
    request: Request,
    base_token: str = Form("WBNB"),
    quote_token: str = Form("USDT"),
    amount: str = Form("0.001"),
    side: str = Form("SELL"),
):
    user, redir = require_user(request)
    if redir:
        return redir
    resp = custody_redirect(request, "trade")
    venue = current_venue(user["id"])
    try:
        if venue.is_cex:
            client = await cex_service.binance_client_for_user(user["id"])
            sym = venues.binance_symbol(base_token, quote_token)
            price = await client.ticker_price(sym)
            amt = float(amount)
            if side.strip().upper() == "SELL":
                out = amt * price
                flash_set(
                    resp,
                    f"[Binance] 报价 SELL {amount} {base_token} → 约 {out:.6g} {quote_token} · 价 {price}",
                    "ok",
                )
            else:
                out = amt / price if price else 0
                flash_set(
                    resp,
                    f"[Binance] 报价 BUY {amount} {quote_token} → 约 {out:.6g} {base_token} · 价 {price}",
                    "ok",
                )
        else:
            q = await gateway_api.quote_router_swap(
                chain_network=venue.chain_network,
                connector=venue.connector,
                base_token=base_token.strip(),
                quote_token=quote_token.strip(),
                amount=amount.strip(),
                side=side.strip().upper(),
            )
            flash_set(
                resp,
                f"[{venue.label}] 报价 {side.upper()} {amount} {base_token} → 约 {q.get('amountOut')} {quote_token} · 价 {q.get('price')} · {q.get('routePath', '')}",
                "ok",
            )
    except Exception as e:
        flash_set(resp, f"报价失败：{e}", "error")
    return resp


@app.post("/custody/dex/swap")
async def custody_dex_swap(
    request: Request,
    base_token: str = Form("WBNB"),
    quote_token: str = Form("USDT"),
    amount: str = Form("0.001"),
    side: str = Form("SELL"),
    slippage_pct: str = Form("2"),
):
    user, redir = require_user(request)
    if redir:
        return redir
    resp = custody_redirect(request, "trade")
    venue = current_venue(user["id"])
    if venue.is_cex:
        if not cex_service.has_binance(user["id"]):
            flash_set(resp, "请先绑定 Binance API", "error")
            return resp
    else:
        w = db.get_custody_wallet(user["id"], venue.wallet_kind)
        if not w or not int(w["gateway_bound"] or 0):
            flash_set(resp, "请先绑定 Gateway", "error")
            return resp
    try:
        if venue.is_cex:
            client = await cex_service.binance_client_for_user(user["id"])
            sym = venues.binance_symbol(base_token, quote_token)
            side_u = side.strip().upper()
            if side_u == "BUY":
                result = await client.market_order(
                    symbol=sym, side="BUY", quote_order_qty=amount.strip()
                )
            else:
                result = await client.market_order(
                    symbol=sym, side="SELL", quantity=amount.strip()
                )
            tx = str(result.get("orderId") or "")
            out = str(
                result.get("executedQty") or result.get("cummulativeQuoteQty") or ""
            )
            db.add_dex_trade(
                user["id"],
                side_u,
                base_token.strip(),
                quote_token.strip(),
                amount.strip(),
                out,
                tx,
                "ok",
                detail=f"[binance] {result}"[:800],
            )
            flash_set(resp, f"[Binance] 下单成功 · orderId={tx or '见详情'}", "ok")
        else:
            w = db.get_custody_wallet(user["id"], venue.wallet_kind)
            result = await gateway_api.execute_router_swap(
                chain_network=venue.chain_network,
                connector=venue.connector,
                base_token=base_token.strip(),
                quote_token=quote_token.strip(),
                amount=amount.strip(),
                side=side.strip().upper(),
                wallet_address=w["address"],
                slippage_pct=slippage_pct.strip(),
            )
            tx = ""
            if isinstance(result, dict):
                tx = str(
                    result.get("txHash")
                    or result.get("signature")
                    or result.get("hash")
                    or ""
                )
            db.add_dex_trade(
                user["id"],
                side.strip().upper(),
                base_token.strip(),
                quote_token.strip(),
                amount.strip(),
                str(result.get("amountOut", "")) if isinstance(result, dict) else "",
                tx,
                "ok",
                detail=str(result)[:800],
            )
            flash_set(resp, f"[{venue.label}] 兑换已提交 · tx={tx or '见详情'}", "ok")
    except Exception as e:
        db.add_dex_trade(
            user["id"],
            side.strip().upper(),
            base_token.strip(),
            quote_token.strip(),
            amount.strip(),
            "",
            "",
            "error",
            detail=str(e)[:800],
        )
        flash_set(resp, f"兑换失败：{e}", "error")
    return resp


@app.post("/custody/dex/strategy")
async def custody_dex_strategy(
    request: Request,
    enabled: str = Form("0"),
    base_token: str = Form("WBNB"),
    quote_token: str = Form("USDT"),
    side: str = Form("SELL"),
    amount: str = Form("0.001"),
    interval_min: int = Form(60),
    max_per_day: int = Form(3),
    slippage_pct: str = Form("2"),
):
    user, redir = require_user(request)
    if redir:
        return redir
    resp = custody_redirect(request, "trade")
    venue = current_venue(user["id"])
    blocked = _venue_trade_ready(user, venue, resp)
    if blocked:
        return blocked
    en = 1 if enabled in ("1", "on", "true", "yes") else 0
    try:
        amt = float(amount)
        if amt <= 0 or amt > 1:
            raise ValueError("单笔数量请控制在 (0, 1]（安全默认上限）")
        if interval_min < 5:
            raise ValueError("间隔至少 5 分钟")
        if max_per_day < 1 or max_per_day > 48:
            raise ValueError("每日次数 1–48")
    except ValueError as e:
        flash_set(resp, str(e), "error")
        return resp
    db.upsert_dex_strategy(
        user["id"],
        enabled=en,
        base_token=base_token.strip().upper(),
        quote_token=quote_token.strip().upper(),
        side=side.strip().upper(),
        amount=str(amount).strip(),
        interval_min=int(interval_min),
        max_per_day=int(max_per_day),
        slippage_pct=str(slippage_pct).strip(),
        venue_id=venue.id,
    )
    flash_set(resp, "自动策略已保存" + ("并启用" if en else "（已停用）"), "ok")
    return resp


@app.post("/custody/grid/strategy")
async def custody_grid_strategy(
    request: Request,
    enabled: str = Form("0"),
    base_token: str = Form("WBNB"),
    quote_token: str = Form("USDT"),
    lower_price: str = Form(...),
    upper_price: str = Form(...),
    grid_count: int = Form(5),
    quote_per_grid: str = Form("5"),
    interval_min: int = Form(5),
    max_per_day: int = Form(24),
    slippage_pct: str = Form("2"),
    reset_levels: str = Form("0"),
):
    user, redir = require_user(request)
    if redir:
        return redir
    resp = custody_redirect(request, "trade")
    venue = current_venue(user["id"])
    blocked = _venue_trade_ready(user, venue, resp)
    if blocked:
        return blocked
    en = 1 if enabled in ("1", "on", "true", "yes") else 0
    try:
        lo = float(lower_price)
        hi = float(upper_price)
        qpg = float(quote_per_grid)
        if lo <= 0 or hi <= lo:
            raise ValueError("价格区间需满足 upper > lower > 0")
        if grid_count < 2 or grid_count > 30:
            raise ValueError("格子数 2–30")
        if qpg <= 0 or qpg > 500:
            raise ValueError("每格投入请控制在 (0, 500] USDT 等值")
        if interval_min < 3:
            raise ValueError("成交冷却至少 3 分钟")
        if max_per_day < 1 or max_per_day > 96:
            raise ValueError("每日成交上限 1–96")
        # sanity: total quote exposure hint
        if qpg * grid_count > 2000:
            raise ValueError("总名义敞口过大（每格×格子数 > 2000），请降低")
    except ValueError as e:
        flash_set(resp, str(e), "error")
        return resp
    try:
        db.upsert_grid_strategy(
            user["id"],
            enabled=en,
            base_token=base_token.strip().upper(),
            quote_token=quote_token.strip().upper(),
            lower_price=str(lower_price).strip(),
            upper_price=str(upper_price).strip(),
            grid_count=int(grid_count),
            quote_per_grid=str(quote_per_grid).strip(),
            interval_min=int(interval_min),
            max_per_day=int(max_per_day),
            slippage_pct=str(slippage_pct).strip(),
            reset_levels=reset_levels in ("1", "on", "true", "yes"),
            venue_id=venue.id,
        )
        flash_set(
            resp,
            "现货网格已保存" + ("并启用（已自动停用定时兑换）" if en else "（已停用）"),
            "ok",
        )
    except Exception as e:
        flash_set(resp, f"保存失败：{e}", "error")
    return resp


@app.post("/custody/grid/pause")
async def custody_grid_pause(request: Request):
    user, redir = require_user(request)
    if redir:
        return redir
    resp = custody_redirect(request, "trade")
    g = db.get_grid_strategy(user["id"])
    if not g:
        flash_set(resp, "尚未配置网格", "error")
        return resp
    db.set_grid_enabled(user["id"], 0, clear_error=False)
    flash_set(resp, "网格已暂停（参数与持仓保留）", "ok")
    return resp


@app.post("/custody/grid/resume")
async def custody_grid_resume(request: Request):
    user, redir = require_user(request)
    if redir:
        return redir
    resp = custody_redirect(request, "trade")
    venue = current_venue(user["id"])
    blocked = _venue_trade_ready(user, venue, resp)
    if blocked:
        return blocked
    g = db.get_grid_strategy(user["id"])
    if not g:
        flash_set(resp, "尚未配置网格", "error")
        return resp
    db.set_grid_enabled(user["id"], 1)
    flash_set(resp, "网格已恢复运行", "ok")
    return resp


@app.post("/custody/grid/check")
async def custody_grid_check(request: Request):
    user, redir = require_user(request)
    if redir:
        return redir
    resp = custody_redirect(request, "trade")
    venue = current_venue(user["id"])
    blocked = _venue_trade_ready(user, venue, resp)
    if blocked:
        return blocked
    try:
        result = await grid_worker.check_grid_now(user["id"])
        action = result.get("action", "?")
        mid = result.get("mid")
        mid_s = f"{mid:.6g}" if isinstance(mid, (int, float)) else str(mid or "-")
        if action == "HOLD":
            flash_set(resp, f"已检查 · 标记价 {mid_s} · 无需成交", "ok")
        elif action == "PEEK":
            flash_set(resp, f"已刷新标记价 {mid_s}（网格暂停中，未下单）", "info")
        elif action in ("BUY", "SELL"):
            tx = result.get("tx") or ""
            flash_set(
                resp,
                f"已检查并成交 · {action} · 价 {mid_s}" + (f" · tx={tx[:14]}…" if tx else ""),
                "ok",
            )
        else:
            flash_set(resp, f"已检查 · {action} · 价 {mid_s}", "ok")
    except Exception as e:
        flash_set(resp, f"检查失败：{e}", "error")
        g = db.get_grid_strategy(user["id"])
        if g:
            db.touch_grid_run(user["id"], error=str(e), status="error", count_run=False, bump_last_run=False)
    return resp


@app.post("/custody/create-wallet")
async def custody_create_wallet(request: Request):
    user, redir = require_user(request)
    if redir:
        return redir
    t = require_terms(user)
    if t:
        return t
    resp = custody_redirect(request, "deposit")
    sub = db.active_subscription(user["id"])
    if not sub:
        flash_set(resp, "请先订阅套餐后再开通托管钱包", "error")
        return RedirectResponse("/pricing", status_code=302)
    if not int(sub["allow_live"]) and not user["is_admin"]:
        flash_set(resp, "当前套餐不含托管热钱包，请升级 Pro/Elite", "error")
        return resp
    venue = current_venue(user["id"])
    if db.get_custody_wallet(user["id"], venue.wallet_kind):
        flash_set(resp, f"{venue.label} 托管钱包已存在", "info")
        return resp
    try:
        if venue.wallet_kind == "solana":
            address, priv = wallet.generate_solana_wallet()
            chain = "solana"
        else:
            address, priv = wallet.generate_evm_wallet()
            chain = venue.chain_tag if venue.chain_tag in ("bsc", "ethereum", "base") else "bsc"
        enc = crypto_box.encrypt_text(priv)
        db.create_custody_wallet(
            user["id"], chain, address, enc, wallet_kind=venue.wallet_kind
        )
        flash_set(resp, f"已生成专属 {venue.label} 充值地址", "ok")
    except Exception as e:
        flash_set(resp, f"生成失败：{e}", "error")
    return resp


def _custody_live_gate(user, resp):
    """Return redirect/response if user cannot use live custody; else None."""
    sub = db.active_subscription(user["id"])
    if not sub:
        flash_set(resp, "请先订阅套餐", "error")
        return RedirectResponse("/pricing", status_code=302)
    if not int(sub["allow_live"]) and not user["is_admin"]:
        flash_set(resp, "当前套餐不含托管热钱包", "error")
        return resp
    return None


def _venue_trade_ready(user, venue, resp):
    """Flash+return resp if venue trading prerequisites missing; else None."""
    if venue.is_cex:
        if not cex_service.has_binance(user["id"]):
            flash_set(resp, "请先绑定 Binance API", "error")
            return resp
        return None
    w = db.get_custody_wallet(user["id"], venue.wallet_kind)
    if not w or not int(w["gateway_bound"] or 0):
        flash_set(resp, "请先绑定 Gateway", "error")
        return resp
    return None


@app.post("/custody/add-wallet")
async def custody_add_wallet(request: Request):
    """Generate a new address into grace slot (does not change main)."""
    user, redir = require_user(request)
    if redir:
        return redir
    t = require_terms(user)
    if t:
        return t
    resp = custody_redirect(request, "deposit")
    gate = _custody_live_gate(user, resp)
    if gate:
        return gate
    venue = current_venue(user["id"])
    if not db.get_custody_wallet(user["id"], venue.wallet_kind):
        flash_set(resp, "请先生成主充值地址", "error")
        return resp
    try:
        if venue.wallet_kind == "solana":
            address, priv = wallet.generate_solana_wallet()
            chain = "solana"
        else:
            address, priv = wallet.generate_evm_wallet()
            chain = venue.chain_tag if venue.chain_tag in ("bsc", "ethereum", "base") else "bsc"
        enc = crypto_box.encrypt_text(priv)
        cooldown = 0 if int(user["is_admin"] or 0) else db.CUSTODY_ROTATE_COOLDOWN_DAYS
        info = db.add_custody_wallet_slot(
            user["id"],
            chain,
            address,
            enc,
            cooldown_days=cooldown,
            wallet_kind=venue.wallet_kind,
        )
        flash_set(
            resp,
            f"已添加新地址（过渡）· {info.get('new_address', '')[:10]}… · 过渡槽 {info.get('grace_count', '?')}/{db.CUSTODY_MAX_GRACE} · 可在列表中「设为主」",
            "ok",
        )
    except Exception as e:
        flash_set(resp, f"添加失败：{e}", "error")
    return resp


@app.post("/custody/set-main")
async def custody_set_main(request: Request, wallet_id: int = Form(...)):
    """Promote a grace address to main deposit address."""
    user, redir = require_user(request)
    if redir:
        return redir
    t = require_terms(user)
    if t:
        return t
    resp = custody_redirect(request, "deposit")
    gate = _custody_live_gate(user, resp)
    if gate:
        return gate
    try:
        info = db.set_main_custody_wallet(user["id"], int(wallet_id))
        try:
            db.set_grid_enabled(user["id"], 0, clear_error=False)
        except Exception:
            pass
        flash_set(
            resp,
            f"已设为主地址 · {info.get('new_address', '')[:10]}… · 旧主转入过渡（{info.get('grace_count', '?')}/{db.CUSTODY_MAX_GRACE}）· 请向新主地址充值并重新绑定 Gateway",
            "ok",
        )
    except Exception as e:
        flash_set(resp, f"设主失败：{e}", "error")
    return resp


@app.post("/custody/rotate-wallet")
async def custody_rotate_wallet(request: Request):
    """Legacy one-shot: add + set-main. Prefer /custody/add-wallet + /custody/set-main."""
    user, redir = require_user(request)
    if redir:
        return redir
    t = require_terms(user)
    if t:
        return t
    resp = custody_redirect(request, "deposit")
    gate = _custody_live_gate(user, resp)
    if gate:
        return gate
    venue = current_venue(user["id"])
    if not db.get_custody_wallet(user["id"], venue.wallet_kind):
        flash_set(resp, "请先生成主充值地址", "error")
        return resp
    try:
        if venue.wallet_kind == "solana":
            address, priv = wallet.generate_solana_wallet()
            chain = "solana"
        else:
            address, priv = wallet.generate_evm_wallet()
            chain = venue.chain_tag if venue.chain_tag in ("bsc", "ethereum", "base") else "bsc"
        enc = crypto_box.encrypt_text(priv)
        cooldown = 0 if int(user["is_admin"] or 0) else db.CUSTODY_ROTATE_COOLDOWN_DAYS
        info = db.rotate_custody_wallet(
            user["id"],
            chain,
            address,
            enc,
            cooldown_days=cooldown,
            wallet_kind=venue.wallet_kind,
        )
        try:
            db.set_grid_enabled(user["id"], 0, clear_error=False)
        except Exception:
            pass
        flash_set(
            resp,
            f"已更换主地址 · 旧址转入过渡（仍可到账，过渡槽 {info.get('grace_count', '?')}/{db.CUSTODY_MAX_GRACE}）· 请向新主地址充值并重新绑定 Gateway",
            "ok",
        )
    except Exception as e:
        flash_set(resp, f"更换失败：{e}", "error")
    return resp


@app.post("/custody/whitelist/add")
async def custody_whitelist_add(
    request: Request,
    address: str = Form(...),
    label: str = Form(""),
    network: str = Form(""),
):
    user, redir = require_user(request)
    if redir:
        return redir
    t = require_terms(user)
    if t:
        return t
    resp = custody_redirect(request, "withdraw")
    venue = current_venue(user["id"])
    try:
        raw = address.strip()
        net = (network or "").strip().upper()
        if venue.is_cex:
            if not net:
                raise ValueError("请选择提现网络（如 BSC / ETH / SOL）")
            if len(raw) < 6:
                raise ValueError("地址无效")
            chain = net
            addr = raw
        else:
            addr = wallet.normalize_address(raw)
            chain = venue.chain_tag or settings.custody_chain
        db.add_whitelist(user["id"], chain, addr, label.strip()[:40])
        flash_set(resp, "白名单地址已添加", "ok")
    except Exception as e:
        flash_set(resp, f"添加失败：{e}", "error")
    return resp


@app.post("/custody/whitelist/{item_id}/delete")
async def custody_whitelist_delete(item_id: int, request: Request):
    user, redir = require_user(request)
    if redir:
        return redir
    db.delete_whitelist(item_id, user["id"])
    resp = custody_redirect(request, "withdraw")
    flash_set(resp, "已删除白名单地址", "ok")
    return resp


@app.post("/custody/withdraw")
async def custody_withdraw(
    request: Request,
    whitelist_id: int = Form(...),
    asset: str = Form("USDT"),
    amount: str = Form(...),
):
    user, redir = require_user(request)
    if redir:
        return redir
    t = require_terms(user)
    if t:
        return t
    resp = custody_redirect(request, "withdraw")
    venue = current_venue(user["id"])
    wl = db.get_whitelist(whitelist_id, user["id"])
    if not wl:
        flash_set(resp, "白名单地址无效", "error")
        return resp
    amt = amount.strip()
    coin = asset.strip().upper()[:16]
    try:
        if float(amt) <= 0:
            raise ValueError("amount")
    except Exception:
        flash_set(resp, "金额无效", "error")
        return resp

    if venue.is_cex:
        if not cex_service.has_binance(user["id"]):
            flash_set(resp, "请先绑定 Binance API", "error")
            return resp
        cred = db.get_cex_credentials(user["id"], "binance")
        if cred and not int(cred["allow_withdraw"] or 0):
            flash_set(resp, "当前 API 绑定未开启提现权限开关", "error")
            return resp
        try:
            client = await cex_service.binance_client_for_user(user["id"])
            result = await client.withdraw(
                coin=coin,
                address=wl["address"],
                amount=amt,
                network=str(wl["chain"] or "").upper(),
            )
            wid = str(result.get("id") or result.get("withdrawOrderId") or "")
            db.create_withdraw_request(
                user["id"],
                whitelist_id,
                coin,
                amt,
                status="submitted",
                note=f"binance withdraw id={wid} raw={result}"[:500],
            )
            flash_set(resp, f"Binance 提现已提交 · id={wid or '见记录'}", "ok")
        except Exception as e:
            db.create_withdraw_request(
                user["id"],
                whitelist_id,
                coin,
                amt,
                status="error",
                note=str(e)[:500],
            )
            flash_set(resp, f"提现失败：{e}", "error")
        return resp

    if not db.get_custody_wallet(user["id"], venue.wallet_kind):
        flash_set(resp, "请先生成托管充值地址", "error")
        return resp
    db.create_withdraw_request(user["id"], whitelist_id, coin, amt)
    flash_set(resp, "提现申请已提交，等待管理员审核打款（骨架）", "ok")
    return resp


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    user, redir = require_user(request)
    if redir:
        return redir
    user_bots = db.list_user_bots(user["id"])
    engine_up = await bots.container_running()
    gw_up = await bots.gateway_running()
    status_txt = ""
    sub = db.active_subscription(user["id"])
    if sub and engine_up:
        try:
            status_txt = await bots.bot_status_text()
        except Exception as e:
            status_txt = str(e)
    return html(
        request,
        "dashboard.html",
        user_bots=user_bots,
        engine_up=engine_up,
        gw_up=gw_up,
        status_txt=status_txt,
    )


@app.post("/bots/create")
async def bots_create(
    request: Request,
    name: str = Form(...),
    trading_pair: str = Form("BTC-USDT"),
    mode: str = Form("paper"),
):
    user = get_session_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    sub = db.active_subscription(user["id"])
    resp = RedirectResponse("/dashboard", status_code=302)
    if not sub:
        resp = RedirectResponse("/pricing", status_code=302)
        flash_set(resp, "请先订阅套餐", "error")
        return resp
    if db.count_user_bots(user["id"]) >= int(sub["max_bots"]):
        flash_set(resp, "已达当前套餐机器人上限", "error")
        return resp
    if mode == "live" and not int(sub["allow_live"]):
        flash_set(resp, "当前套餐不支持实盘，请升级 Pro/Elite", "error")
        return resp
    if mode != "paper":
        flash_set(resp, "实盘开通需联系管理员绑定交易所密钥后启用", "error")
        return resp
    try:
        cfg = await bots.create_paper_bot(user["id"], name, trading_pair.strip().upper())
        db.create_bot(user["id"], name.strip(), cfg, "paper")
        flash_set(resp, f"已创建纸面机器人配置 {cfg}", "ok")
    except Exception as e:
        flash_set(resp, f"创建失败：{e}", "error")
    return resp


@app.post("/bots/{bot_id}/start")
async def bots_start(bot_id: int, request: Request):
    user = get_session_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    if not db.active_subscription(user["id"]):
        return RedirectResponse("/pricing", status_code=302)
    bot = db.get_bot(bot_id, user["id"])
    resp = RedirectResponse("/dashboard", status_code=302)
    if not bot:
        return resp
    try:
        await bots.start_bot(bot["config_file"])
        # mark others stopped for this user (single engine)
        for b in db.list_user_bots(user["id"]):
            if b["id"] != bot_id and b["status"] == "running":
                db.set_bot_status(b["id"], "stopped")
        db.set_bot_status(bot_id, "running")
        flash_set(resp, "机器人已启动（若有旧策略会自动替换）", "ok")
    except Exception as e:
        flash_set(resp, f"启动失败：{e}", "error")
    return resp


@app.post("/bots/{bot_id}/stop")
async def bots_stop(bot_id: int, request: Request):
    user = get_session_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    bot = db.get_bot(bot_id, user["id"])
    resp = RedirectResponse("/dashboard", status_code=302)
    if not bot:
        return resp
    try:
        await bots.stop_bot(bot["config_file"])
        db.set_bot_status(bot_id, "stopped")
        flash_set(resp, "已发送停止指令", "ok")
    except Exception as e:
        flash_set(resp, f"停止失败：{e}", "error")
    return resp


def _password_policy_ok(password: str) -> str | None:
    if len(password or "") < 8:
        return "新密码至少 8 位"
    return None


@app.get("/admin", response_class=HTMLResponse)
async def admin(request: Request):
    user = get_session_user(request)
    if not user or not user["is_admin"]:
        return RedirectResponse("/", status_code=302)
    return html(
        request,
        "admin.html",
        stats=db.admin_stats(),
        users=db.list_users_admin(),
        withdraws=db.list_withdraw_requests_admin(),
    )


@app.post("/admin/password/self")
async def admin_change_own_password(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
):
    user = get_session_user(request)
    if not user or not user["is_admin"]:
        return RedirectResponse("/", status_code=302)
    resp = RedirectResponse("/admin", status_code=302)
    fresh = db.get_user(user["id"])
    if not fresh or not pwd.verify(current_password, fresh["password_hash"]):
        flash_set(resp, "当前密码不正确", "error")
        return resp
    err = _password_policy_ok(new_password)
    if err:
        flash_set(resp, err, "error")
        return resp
    if new_password != confirm_password:
        flash_set(resp, "两次新密码不一致", "error")
        return resp
    if pwd.verify(new_password, fresh["password_hash"]):
        flash_set(resp, "新密码不能与当前密码相同", "error")
        return resp
    db.set_user_password(user["id"], pwd.hash(new_password))
    flash_set(
        resp,
        "后台密码已更新。若登录页仍显示默认备注，请改 .env 的 ADMIN_PASSWORD 或设 SHOW_ADMIN_HINT=0",
        "ok",
    )
    return resp


@app.post("/admin/password/user")
async def admin_reset_user_password(
    request: Request,
    user_id: int = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
):
    user = get_session_user(request)
    if not user or not user["is_admin"]:
        return RedirectResponse("/", status_code=302)
    resp = RedirectResponse("/admin", status_code=302)
    err = _password_policy_ok(new_password)
    if err:
        flash_set(resp, err, "error")
        return resp
    if new_password != confirm_password:
        flash_set(resp, "两次新密码不一致", "error")
        return resp
    target = db.get_user(int(user_id))
    if not target:
        flash_set(resp, "用户不存在", "error")
        return resp
    db.set_user_password(int(user_id), pwd.hash(new_password))
    flash_set(resp, f"已重置用户密码 · {target['email']}", "ok")
    return resp


@app.post("/account/password")
async def account_change_password(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
):
    """Any logged-in user can change their own password."""
    user = get_session_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    resp = RedirectResponse("/dashboard", status_code=302)
    fresh = db.get_user(user["id"])
    if not fresh or not pwd.verify(current_password, fresh["password_hash"]):
        flash_set(resp, "当前密码不正确", "error")
        return resp
    err = _password_policy_ok(new_password)
    if err:
        flash_set(resp, err, "error")
        return resp
    if new_password != confirm_password:
        flash_set(resp, "两次新密码不一致", "error")
        return resp
    if pwd.verify(new_password, fresh["password_hash"]):
        flash_set(resp, "新密码不能与当前密码相同", "error")
        return resp
    db.set_user_password(user["id"], pwd.hash(new_password))
    flash_set(resp, "密码已更新", "ok")
    return resp


@app.post("/admin/withdraw/{req_id}/{action}")
async def admin_withdraw_action(req_id: int, action: str, request: Request):
    user = get_session_user(request)
    if not user or not user["is_admin"]:
        return RedirectResponse("/", status_code=302)
    resp = RedirectResponse("/admin", status_code=302)
    if action not in ("approve", "reject", "paid"):
        flash_set(resp, "未知操作", "error")
        return resp
    status = {"approve": "approved", "reject": "rejected", "paid": "paid"}[action]
    db.set_withdraw_status(req_id, status, note=f"by admin {user['email']}")
    flash_set(resp, f"提现单已标记为 {status}", "ok")
    return resp


@app.get("/health")
async def health():
    try:
        engine = await bots.container_running()
    except Exception:
        engine = False
    try:
        gateway = await bots.gateway_running()
    except Exception:
        gateway = False
    return {"ok": True, "engine": engine, "gateway": gateway}
