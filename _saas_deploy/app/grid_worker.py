"""Pancake spot grid runner (market-swap approximation via Gateway)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Optional

from . import cex_service, db, gateway_api, venues

log = logging.getLogger("grid_worker")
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


def _bound_ok(user_id: int, venue: venues.Venue, w) -> bool:
    if venue.is_cex:
        return cex_service.has_binance(user_id)
    return bool(w and int(w["gateway_bound"] or 0))


def _extract_price(quote: dict) -> float:
    for key in ("price", "expectedAmountOut", "amountOut"):
        raw = quote.get(key)
        if raw is None:
            continue
        try:
            v = float(raw)
            if v > 0:
                # amountOut alone is not price; prefer explicit price
                if key == "price":
                    return v
        except Exception:
            continue
    # fallback: price ≈ quote_out / base_in for SELL of 1 unit-ish
    try:
        out = float(quote.get("amountOut") or 0)
        # if we quoted SELL amount A, price ~ out/A — caller should pass consistent amount
        return out
    except Exception:
        return 0.0


async def fetch_mid_price(
    base: str,
    quote: str,
    probe_amount: str = "0.01",
    *,
    venue: venues.Venue | None = None,
    user_id: int | None = None,
) -> float:
    v = venue or venues.get_venue(venues.DEFAULT_VENUE_ID)
    if v.is_cex:
        if user_id is None:
            raise RuntimeError("缺少用户以读取 Binance 行情")
        client = await cex_service.binance_client_for_user(user_id)
        price = await client.ticker_price(venues.binance_symbol(base, quote))
        if price <= 0:
            raise RuntimeError("无法获取 Binance 中间价")
        return price
    q = await gateway_api.quote_router_swap(
        chain_network=v.chain_network,
        connector=v.connector,
        base_token=base,
        quote_token=quote,
        amount=probe_amount,
        side="SELL",
    )
    price = 0.0
    if isinstance(q, dict):
        try:
            if q.get("price") is not None:
                price = float(q["price"])
            elif q.get("amountOut") is not None:
                price = float(q["amountOut"]) / float(probe_amount)
        except Exception:
            price = 0.0
    if price <= 0:
        raise RuntimeError(f"无法获取中间价: {q}")
    return price


async def _exec_swap(
    user_id: int,
    *,
    base: str,
    quote: str,
    amount: str,
    side: str,
    wallet: str,
    slip: str,
    detail: str,
    venue: venues.Venue,
) -> dict:
    if venue.is_cex:
        client = await cex_service.binance_client_for_user(user_id)
        symbol = venues.binance_symbol(base, quote)
        side_u = side.upper()
        if side_u == "BUY":
            result = await client.market_order(
                symbol=symbol, side="BUY", quote_order_qty=amount
            )
        else:
            result = await client.market_order(
                symbol=symbol, side="SELL", quantity=amount
            )
        tx = str(result.get("orderId") or result.get("clientOrderId") or "")
        amount_out = str(result.get("executedQty") or result.get("cummulativeQuoteQty") or "")
        db.add_dex_trade(
            user_id,
            side_u,
            base,
            quote,
            amount,
            amount_out,
            tx,
            "ok",
            detail=f"[binance] {detail}"[:800],
        )
        return {"result": result, "tx": tx, "amount_out": amount_out}

    result = await gateway_api.execute_router_swap(
        chain_network=venue.chain_network,
        connector=venue.connector,
        base_token=base,
        quote_token=quote,
        amount=amount,
        side=side,
        wallet_address=wallet,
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
    db.add_dex_trade(
        user_id,
        side,
        base,
        quote,
        amount,
        amount_out,
        tx,
        "ok",
        detail=detail[:800],
    )
    return {"result": result, "tx": tx, "amount_out": amount_out}


async def peek_grid_price(user_id: int) -> dict[str, Any]:
    """Refresh mark price without trading (works while paused)."""
    strat = db.get_grid_strategy(user_id)
    if not strat:
        raise RuntimeError("尚未配置网格")
    venue = _venue_for_strategy(strat)
    w = db.get_custody_wallet(user_id, venue.wallet_kind) if venue.is_dex else None
    if not _bound_ok(user_id, venue, w):
        raise RuntimeError("请先绑定 Binance API" if venue.is_cex else "请先绑定 Gateway")
    base = strat["base_token"].strip()
    quote = strat["quote_token"].strip()
    mid = await fetch_mid_price(base, quote, venue=venue, user_id=user_id)
    status = "armed" if int(strat["enabled"] or 0) else (strat["status"] or "paused")
    if status == "ok":
        status = "armed"
    db.touch_grid_run(
        user_id,
        error="",
        status=status if status in ("armed", "paused", "idle") else "armed",
        last_price=f"{mid:.6g}",
        count_run=False,
        bump_last_run=False,
    )
    return {"ok": True, "action": "PEEK", "mid": mid}


async def check_grid_now(user_id: int) -> dict[str, Any]:
    """Manual check: trade if enabled (bypass worker cooldown); else price peek only."""
    strat = db.get_grid_strategy(user_id)
    if not strat:
        raise RuntimeError("尚未配置网格")
    if int(strat["enabled"] or 0):
        return await run_grid_tick(user_id)
    return await peek_grid_price(user_id)


async def run_grid_tick(user_id: int) -> dict[str, Any]:
    strat = db.get_grid_strategy(user_id)
    if not strat or not int(strat["enabled"] or 0):
        raise RuntimeError("网格未启用")

    venue = _venue_for_strategy(strat)
    w = db.get_custody_wallet(user_id, venue.wallet_kind) if venue.is_dex else None
    if not _bound_ok(user_id, venue, w):
        raise RuntimeError("请先绑定 Binance API" if venue.is_cex else "请先绑定 Gateway")
    base = strat["base_token"].strip()
    quote = strat["quote_token"].strip()
    slip = (strat["slippage_pct"] or "2").strip()
    quote_per = (strat["quote_per_grid"] or "5").strip()
    levels = db.parse_grid_levels(strat)
    prices = levels.get("prices") or []
    slots = levels.get("slots") or []
    if len(prices) < 3 or len(slots) != len(prices) - 1:
        levels = db.build_grid_levels(
            float(strat["lower_price"]),
            float(strat["upper_price"]),
            int(strat["grid_count"]),
        )
        prices = levels["prices"]
        slots = levels["slots"]

    day = _day()
    runs = int(strat["runs_today"] or 0) if strat["runs_day"] == day else 0
    if runs >= int(strat["max_per_day"] or 24):
        raise RuntimeError("已达今日网格成交上限")

    mid = await fetch_mid_price(base, quote, venue=venue, user_id=user_id)
    n_slots = len(slots)

    # 1) Sell first: holding slot i sells when mid >= prices[i+1]
    for i in range(n_slots - 1, -1, -1):
        slot = slots[i]
        if not slot.get("holding"):
            continue
        target = float(prices[i + 1])
        if mid + 1e-12 < target:
            continue
        held = str(slot.get("base_held") or "0")
        try:
            if float(held) <= 0:
                slot["holding"] = False
                slot["base_held"] = "0"
                continue
        except Exception:
            continue
        detail = f"[grid] SELL L{i}→{i+1} mid={mid:.6g} target={target:.6g}"
        out = await _exec_swap(
            user_id,
            base=base,
            quote=quote,
            amount=held,
            side="SELL",
            wallet=(w["address"] if w else ""),
            slip=slip,
            detail=detail,
            venue=venue,
        )
        slot["holding"] = False
        slot["base_held"] = "0"
        slot["buy_price"] = ""
        levels["slots"] = slots
        db.touch_grid_run(
            user_id, status="ok", last_price=f"{mid:.10g}", levels=levels
        )
        return {"ok": True, "action": "SELL", "level": i, "mid": mid, **out}

    # 2) Buy: empty slot i buys when mid <= prices[i]
    for i in range(n_slots):
        slot = slots[i]
        if slot.get("holding"):
            continue
        line = float(prices[i])
        if mid - 1e-12 > line:
            continue
        detail = f"[grid] BUY L{i} mid={mid:.6g} line={line:.6g} spend={quote_per} {quote}"
        out = await _exec_swap(
            user_id,
            base=base,
            quote=quote,
            amount=quote_per,
            side="BUY",
            wallet=(w["address"] if w else ""),
            slip=slip,
            detail=detail,
            venue=venue,
        )
        base_got = out.get("amount_out") or ""
        if not base_got:
            # best-effort estimate
            try:
                base_got = f"{float(quote_per) / mid:.10g}"
            except Exception:
                base_got = "0"
        slot["holding"] = True
        slot["base_held"] = str(base_got)
        slot["buy_price"] = f"{line:.10g}"
        levels["slots"] = slots
        db.touch_grid_run(
            user_id, status="ok", last_price=f"{mid:.10g}", levels=levels
        )
        return {"ok": True, "action": "BUY", "level": i, "mid": mid, **out}

    # no fill — refresh mark price only (no cooldown / run count)
    db.touch_grid_run(
        user_id,
        error="",
        status="armed",
        last_price=f"{mid:.6g}",
        levels=levels,
        count_run=False,
        bump_last_run=False,
    )
    return {"ok": True, "action": "HOLD", "mid": mid}


async def _tick():
    for strat in db.list_enabled_grid_strategies():
        uid = int(strat["user_id"])
        try:
            venue = _venue_for_strategy(strat)
            w = db.get_custody_wallet(uid, venue.wallet_kind) if venue.is_dex else None
            if not _bound_ok(uid, venue, w):
                continue
            last = strat["last_run_at"]
            interval = max(3, int(strat["interval_min"] or 5))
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
            if runs >= int(strat["max_per_day"] or 24):
                continue
            result = await run_grid_tick(uid)
            log.info(
                "grid tick user=%s action=%s mid=%s",
                uid,
                result.get("action"),
                result.get("mid"),
            )
        except Exception as e:
            log.warning("grid tick fail user=%s err=%s", uid, e)
            db.touch_grid_run(uid, error=str(e), status="error")
            try:
                db.add_dex_trade(
                    uid,
                    "GRID",
                    strat["base_token"],
                    strat["quote_token"],
                    "",
                    "",
                    "",
                    "error",
                    detail=f"[grid] {e}"[:800],
                )
            except Exception:
                pass


async def _loop():
    while True:
        try:
            await _tick()
        except Exception as e:
            log.exception("grid worker tick error: %s", e)
        await asyncio.sleep(45)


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
