"""Hummingbot Gateway HTTP client (DEV / plain HTTP)."""
from __future__ import annotations

import os
from typing import Any, Optional

import httpx


def gateway_base() -> str:
    return os.getenv("GATEWAY_URL", "http://host.docker.internal:15888").rstrip("/")


async def _req(
    method: str,
    path: str,
    *,
    json_body: dict | None = None,
    params: dict | None = None,
) -> Any:
    url = f"{gateway_base()}{path}"
    async with httpx.AsyncClient(timeout=60.0) as client:
        r = await client.request(method, url, json=json_body, params=params)
        try:
            data = r.json()
        except Exception:
            data = {"raw": r.text}
        if r.status_code >= 400:
            msg = data.get("message") if isinstance(data, dict) else r.text
            raise RuntimeError(f"Gateway {r.status_code}: {msg}")
        return data


async def ping() -> bool:
    try:
        data = await _req("GET", "/")
        return str(data.get("status", "")).lower() == "ok"
    except Exception:
        return False


async def list_wallets() -> Any:
    return await _req("GET", "/wallet")


async def add_wallet(chain: str, private_key: str, set_default: bool = True) -> dict:
    return await _req(
        "POST",
        "/wallet/add",
        json_body={
            "chain": chain,
            "privateKey": private_key,
            "setDefault": set_default,
        },
    )


async def set_default_wallet(chain: str, address: str) -> dict:
    return await _req(
        "POST",
        "/wallet/setDefault",
        json_body={
            "chain": chain,
            "address": address,
        },
    )


async def quote_router_swap(
    *,
    chain_network: str,
    connector: str,
    base_token: str,
    quote_token: str,
    amount: str,
    side: str,
) -> dict:
    return await _req(
        "GET",
        "/trading/router/quote-swap",
        params={
            "chainNetwork": chain_network,
            "connector": connector,
            "baseToken": base_token,
            "quoteToken": quote_token,
            "amount": amount,
            "side": side.upper(),
        },
    )


async def execute_router_swap(
    *,
    chain_network: str,
    connector: str,
    base_token: str,
    quote_token: str,
    amount: str,
    side: str,
    wallet_address: str,
    slippage_pct: Optional[str] = "2",
) -> dict:
    body: dict[str, Any] = {
        "chainNetwork": chain_network,
        "connector": connector,
        "baseToken": base_token,
        "quoteToken": quote_token,
        "amount": amount,
        "side": side.upper(),
        "walletAddress": wallet_address,
    }
    if slippage_pct is not None:
        body["slippagePct"] = float(slippage_pct)
    return await _req("POST", "/trading/router/execute-swap", json_body=body)
