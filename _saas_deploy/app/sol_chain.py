"""Solana mainnet balance helpers via JSON-RPC."""
from __future__ import annotations

import os
from decimal import Decimal, getcontext
from typing import Any

import httpx

getcontext().prec = 50

USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
LAMPORTS_PER_SOL = 1_000_000_000


def _rpc_url() -> str:
    return os.getenv("SOLANA_RPC_URL", DEFAULT_RPC).strip() or DEFAULT_RPC


async def _rpc(method: str, params: list[Any]) -> Any:
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(_rpc_url(), json=payload)
        r.raise_for_status()
        data = r.json()
    if "error" in data:
        raise RuntimeError(str(data["error"]))
    return data.get("result")


def _format_sol(lamports: int) -> str:
    q = Decimal(lamports) / Decimal(LAMPORTS_PER_SOL)
    s = f"{q.normalize():f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def _format_usdc(raw: int, decimals: int = 6) -> str:
    q = Decimal(raw) / (Decimal(10) ** decimals)
    s = f"{q.normalize():f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


async def get_sol_balance(address: str) -> str:
    result = await _rpc("getBalance", [address])
    lamports = int((result or {}).get("value") or 0)
    return _format_sol(lamports)


async def get_usdc_balance(address: str) -> str:
    result = await _rpc(
        "getTokenAccountsByOwner",
        [
            address,
            {"mint": USDC_MINT},
            {"encoding": "jsonParsed"},
        ],
    )
    total = 0
    for acct in (result or {}).get("value") or []:
        try:
            info = acct["account"]["data"]["parsed"]["info"]["tokenAmount"]
            total += int(info.get("amount") or 0)
        except Exception:
            continue
    return _format_usdc(total, 6)


async def get_balances(address: str) -> dict[str, str]:
    sol = await get_sol_balance(address)
    usdc = await get_usdc_balance(address)
    return {"SOL": sol, "USDC": usdc}


async def recent_signatures(address: str, limit: int = 15) -> list[dict[str, Any]]:
    """Best-effort recent inbound markers (signature list only)."""
    result = await _rpc(
        "getSignaturesForAddress",
        [address, {"limit": limit}],
    )
    out: list[dict[str, Any]] = []
    for item in result or []:
        if item.get("err"):
            continue
        out.append(
            {
                "tx_hash": item.get("signature") or "",
                "block_number": int(item.get("slot") or 0),
                "asset": "SOL",
                "amount": "",
                "from_address": "",
                "log_index": 0,
            }
        )
    return out
