"""Background runner for enabled DEX auto strategies (venue-aware)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from . import cex_service, db, gateway_api, venues

log = logging.getLogger("dex_worker")
_task: asyncio.Task | None = None


def _day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _venue_for_strategy(strat) -> venues.Venue:
    vid = None
    try:
        vid = strat["venue_id"] if strat else None
    except Exception:
        vid = None
    if not vid:
        try:
            vid = db.get_user_venue_id(int(strat["user_id"]))
        except Exception:
            vid = venues.DEFAULT_VENUE_ID
    return venues.get_venue(vid)


async def run_one_swap(user_id: int, *, manual: bool = False) -> dict:
    strat = db.get_dex_strategy(user_id)
    if not strat and not manual:
        raise RuntimeError("未配置自动策略")
    venue = _venue_for_strategy(strat) if strat else venues.get_venue(
        db.get_user_venue_id(user_id)
    )
    if venue.is_cex:
        if not cex_service.has_binance(user_id):
            raise RuntimeError("请先绑定 Binance API")
        w = None
    else:
        w = db.get_custody_wallet(user_id, venue.wallet_kind)
        if not w or not int(w["gateway_bound"] or 0):
            raise RuntimeError("请先绑定 Gateway 热钱包")
    base = (strat["base_token"] if strat else venue.default_base).strip()
    quote = (strat["quote_token"] if strat else venue.default_quote).strip()
    side = (strat["side"] if strat else "SELL").strip().upper()
    amount = (strat["amount"] if strat else "0.001").strip()
    slip = (strat["slippage_pct"] if strat else "2").strip()

    if not manual and strat:
        day = _day()
        runs = int(strat["runs_today"] or 0) if strat["runs_day"] == day else 0
        if runs >= int(strat["max_per_day"]):
            raise RuntimeError("已达今日自动兑换上限")

    if venue.is_cex:
        client = await cex_service.binance_client_for_user(user_id)
        sym = venues.binance_symbol(base, quote)
        if side == "BUY":
            result = await client.market_order(
                symbol=sym, side="BUY", quote_order_qty=amount
            )
        else:
            result = await client.market_order(
                symbol=sym, side="SELL", quantity=amount
            )
        tx = str(result.get("orderId") or "")
        amount_out = str(
            result.get("executedQty") or result.get("cummulativeQuoteQty") or ""
        )
        detail = f"[binance] {result}"[:800]
    else:
        result = await gateway_api.execute_router_swap(
            chain_network=venue.chain_network,
            connector=venue.connector,
            base_token=base,
            quote_token=quote,
            amount=amount,
            side=side,
            wallet_address=w["address"],
            slippage_pct=slip,
        )
        tx = ""
        amount_out = ""
        if isinstance(result, dict):
            tx = str(
                result.get("txHash")
                or result.get("signature")
                or result.get("hash")
                or ""
            )
            amount_out = str(result.get("amountOut") or result.get("amount_out") or "")
        detail = str(result)[:800]
    db.add_dex_trade(
        user_id,
        side,
        base,
        quote,
        amount,
        amount_out,
        tx,
        "ok",
        detail=detail,
    )
    if not manual:
        db.touch_dex_run(user_id, status="ok")
    return {"ok": True, "result": result, "tx": tx, "venue_id": venue.id}


async def _tick():
    for strat in db.list_enabled_dex_strategies():
        uid = int(strat["user_id"])
        try:
            venue = _venue_for_strategy(strat)
            if venue.is_cex:
                if not cex_service.has_binance(uid):
                    continue
            else:
                w = db.get_custody_wallet(uid, venue.wallet_kind)
                if not w or not int(w["gateway_bound"] or 0):
                    continue
            last = strat["last_run_at"]
            interval = max(5, int(strat["interval_min"] or 60))
            if last:
                try:
                    t = datetime.fromisoformat(last)
                    if t.tzinfo is None:
                        t = t.replace(tzinfo=timezone.utc)
                    age_min = (datetime.now(timezone.utc) - t).total_seconds() / 60.0
                    if age_min < interval:
                        continue
                except Exception:
                    pass
            day = _day()
            runs = int(strat["runs_today"] or 0) if strat["runs_day"] == day else 0
            if runs >= int(strat["max_per_day"]):
                continue
            await run_one_swap(uid, manual=False)
            log.info("dex auto swap ok user=%s", uid)
        except Exception as e:
            log.warning("dex auto swap fail user=%s err=%s", uid, e)
            db.touch_dex_run(uid, error=str(e), status="error")
            db.add_dex_trade(
                uid,
                strat["side"],
                strat["base_token"],
                strat["quote_token"],
                strat["amount"],
                "",
                "",
                "error",
                detail=str(e)[:800],
            )


async def _loop():
    while True:
        try:
            await _tick()
        except Exception as e:
            log.exception("dex worker tick error: %s", e)
        await asyncio.sleep(60)


def start_worker():
    global _task
    if _task and not _task.done():
        return
    _task = asyncio.create_task(_loop())


def stop_worker():
    global _task
    if _task:
        _task.cancel()
        _task = None
