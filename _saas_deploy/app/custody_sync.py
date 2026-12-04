"""Refresh custody balances and detect deposits (BSC + ETH + Base + Sol)."""
from __future__ import annotations

from . import base_chain, bsc_chain, db, eth_chain, sol_chain, venues

FIRST_LOOKBACK_BSC = 30000
FIRST_LOOKBACK_ETH = 8000
FIRST_LOOKBACK_BASE = 15000
MAX_SPAN_PER_SYNC = 12000


def _row_int(w, key: str, default: int = 0) -> int:
    try:
        return int(w[key] or 0)
    except Exception:
        return default


async def _ingest(user_id: int, deposits: list[dict]) -> int:
    n = 0
    for d in deposits:
        if db.add_deposit(
            user_id,
            d["tx_hash"],
            int(d.get("log_index") or 0),
            d["asset"],
            d.get("amount") or "0",
            d.get("from_address") or "",
            int(d.get("block_number") or 0),
        ):
            n += 1
    return n


async def sync_one_wallet_bsc(user_id: int, w, *, update_ui_balances: bool) -> dict:
    address = w["address"]
    wallet_id = int(w["id"])
    latest = await bsc_chain.latest_block()
    balances = await bsc_chain.get_balances(address)
    last = _row_int(w, "last_scan_block")
    from_block = max(0, latest - FIRST_LOOKBACK_BSC) if last <= 0 else last + 1
    to_block = min(latest, from_block + MAX_SPAN_PER_SYNC - 1)
    if to_block < from_block:
        to_block = latest
    new_count = 0
    scan_error = None
    try:
        new_count += await _ingest(
            user_id, await bsc_chain.scan_usdt_deposits(address, from_block, to_block)
        )
    except Exception as e:
        scan_error = str(e)[:200]
    try:
        new_count += await _ingest(
            user_id,
            await bsc_chain.scan_bnb_deposits_via_bscscan(address, startblock=from_block),
        )
    except Exception:
        pass
    db.update_custody_balances(
        user_id,
        balances["BNB"],
        balances["USDT"],
        last_scan_block=None if scan_error and update_ui_balances else to_block,
        wallet_id=wallet_id,
    )
    return {
        "ok": True,
        "chain": "bsc",
        "balances": balances,
        "new_deposits": new_count,
        "scan_error": scan_error,
    }


async def sync_one_wallet_eth(user_id: int, w, *, update_ui_balances: bool) -> dict:
    address = w["address"]
    wallet_id = int(w["id"])
    latest = await eth_chain.latest_block()
    balances = await eth_chain.get_balances(address)
    last = _row_int(w, "eth_last_scan_block")
    from_block = max(0, latest - FIRST_LOOKBACK_ETH) if last <= 0 else last + 1
    to_block = min(latest, from_block + MAX_SPAN_PER_SYNC - 1)
    if to_block < from_block:
        to_block = latest
    new_count = 0
    scan_error = None
    try:
        new_count = await _ingest(
            user_id, await eth_chain.scan_usdt_deposits(address, from_block, to_block)
        )
    except Exception as e:
        scan_error = str(e)[:200]
    db.update_eth_custody_balances(
        user_id,
        balances["ETH"],
        balances["USDT"],
        last_scan_block=None if scan_error and update_ui_balances else to_block,
        wallet_id=wallet_id,
    )
    return {
        "ok": True,
        "chain": "ethereum",
        "balances": balances,
        "new_deposits": new_count,
        "scan_error": scan_error,
    }


async def sync_one_wallet_base(user_id: int, w, *, update_ui_balances: bool) -> dict:
    address = w["address"]
    wallet_id = int(w["id"])
    latest = await base_chain.latest_block()
    balances = await base_chain.get_balances(address)
    last = _row_int(w, "base_last_scan_block")
    from_block = max(0, latest - FIRST_LOOKBACK_BASE) if last <= 0 else last + 1
    to_block = min(latest, from_block + MAX_SPAN_PER_SYNC - 1)
    if to_block < from_block:
        to_block = latest
    new_count = 0
    scan_error = None
    try:
        new_count = await _ingest(
            user_id, await base_chain.scan_usdc_deposits(address, from_block, to_block)
        )
    except Exception as e:
        scan_error = str(e)[:200]
    db.update_base_custody_balances(
        user_id,
        balances["ETH"],
        balances["USDC"],
        last_scan_block=None if scan_error and update_ui_balances else to_block,
        wallet_id=wallet_id,
    )
    return {
        "ok": True,
        "chain": "base",
        "balances": balances,
        "new_deposits": new_count,
        "scan_error": scan_error,
    }


async def sync_one_wallet_sol(user_id: int, w) -> dict:
    address = w["address"]
    wallet_id = int(w["id"])
    balances = await sol_chain.get_balances(address)
    new_count = 0
    scan_error = None
    try:
        # record recent signatures as markers (amount optional)
        for d in await sol_chain.recent_signatures(address, limit=10):
            if not d.get("tx_hash"):
                continue
            if db.add_deposit(
                user_id,
                d["tx_hash"],
                0,
                "SOL-SIG",
                d.get("amount") or "0",
                "",
                int(d.get("block_number") or 0),
            ):
                new_count += 1
    except Exception as e:
        scan_error = str(e)[:200]
    db.update_sol_custody_balances(
        user_id, balances["SOL"], balances["USDC"], wallet_id=wallet_id
    )
    return {
        "ok": True,
        "chain": "solana",
        "balances": balances,
        "new_deposits": new_count,
        "scan_error": scan_error,
    }


async def sync_one_wallet(user_id: int, w, *, update_ui_balances: bool) -> dict:
    return await sync_one_wallet_bsc(user_id, w, update_ui_balances=update_ui_balances)


def _display_balances(w, venue) -> dict[str, str]:
    if not w:
        return {venue.native_symbol: "0", venue.default_quote: "0"}
    tag = venue.chain_tag
    try:
        if tag == "ethereum":
            return {
                "ETH": w["eth_balance"] or "0",
                "USDT": w["eth_usdt_balance"] or "0",
            }
        if tag == "base":
            return {
                "ETH": w["base_balance"] or "0",
                "USDC": w["base_usdc_balance"] or "0",
            }
        if tag == "solana":
            return {
                "SOL": w["sol_balance"] or "0",
                "USDC": w["sol_usdc_balance"] or "0",
            }
    except Exception:
        pass
    return {
        "BNB": (w["bnb_balance"] or "0"),
        "USDT": (w["usdt_balance"] or "0"),
    }


async def sync_wallet(user_id: int) -> dict:
    venue = venues.get_venue(db.get_user_venue_id(user_id))
    kind = venue.wallet_kind
    w = db.get_custody_wallet(user_id, kind)
    if not w:
        return {"ok": False, "error": "no wallet", "venue_id": venue.id}

    results = []
    new_deposits = 0
    errors: list[str] = []

    if kind == "solana":
        r = await sync_one_wallet_sol(user_id, w)
        results.append(r)
        new_deposits += int(r.get("new_deposits") or 0)
        if r.get("scan_error"):
            errors.append(str(r["scan_error"]))
        for gw in db.list_grace_custody_wallets(user_id, "solana"):
            try:
                r2 = await sync_one_wallet_sol(user_id, gw)
                new_deposits += int(r2.get("new_deposits") or 0)
            except Exception:
                pass
    else:
        # EVM: always refresh all EVM networks for shared address
        for fn in (sync_one_wallet_bsc, sync_one_wallet_eth, sync_one_wallet_base):
            try:
                r = await fn(user_id, w, update_ui_balances=True)
                results.append(r)
                new_deposits += int(r.get("new_deposits") or 0)
                if r.get("scan_error"):
                    errors.append(str(r["scan_error"]))
            except Exception as e:
                errors.append(str(e)[:200])
        for gw in db.list_grace_custody_wallets(user_id, "evm"):
            for fn in (sync_one_wallet_bsc, sync_one_wallet_eth, sync_one_wallet_base):
                try:
                    r2 = await fn(user_id, gw, update_ui_balances=False)
                    new_deposits += int(r2.get("new_deposits") or 0)
                except Exception:
                    pass

    w2 = db.get_custody_wallet(user_id, kind)
    balances = _display_balances(w2, venue)
    return {
        "ok": True,
        "address": w["address"],
        "balances": balances,
        "new_deposits": new_deposits,
        "scan_error": " | ".join(errors) if errors else None,
        "venue_id": venue.id,
        "results": results,
    }
