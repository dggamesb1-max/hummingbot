"""Binance Spot REST (user API keys)."""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from typing import Any, Optional
from urllib.parse import urlencode

import httpx

DEFAULT_BASE = "https://api.binance.com"


def _base_url() -> str:
    return os.getenv("BINANCE_API_URL", DEFAULT_BASE).rstrip("/")


class BinanceClient:
    def __init__(self, api_key: str, api_secret: str):
        self.api_key = (api_key or "").strip()
        self.api_secret = (api_secret or "").strip()
        if not self.api_key or not self.api_secret:
            raise ValueError("缺少 Binance API Key / Secret")
        self._time_offset_ms = 0

    def _sign(self, params: dict[str, Any]) -> str:
        query = urlencode(params, doseq=True)
        return hmac.new(
            self.api_secret.encode("utf-8"),
            query.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _ts(self) -> int:
        return int(time.time() * 1000) + int(self._time_offset_ms)

    async def sync_time(self) -> None:
        async with httpx.AsyncClient(timeout=20.0) as client:
            r = await client.get(f"{_base_url()}/api/v3/time")
            r.raise_for_status()
            server = int(r.json().get("serverTime") or 0)
            local = int(time.time() * 1000)
            self._time_offset_ms = server - local

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        signed: bool = False,
    ) -> Any:
        params = dict(params or {})
        headers = {"X-MBX-APIKEY": self.api_key}
        if signed:
            params["timestamp"] = self._ts()
            params["recvWindow"] = 10000
            params["signature"] = self._sign(params)
        url = f"{_base_url()}{path}"
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.request(method, url, params=params, headers=headers)
            try:
                data = r.json()
            except Exception:
                data = {"raw": r.text}
            if r.status_code >= 400:
                msg = data.get("msg") if isinstance(data, dict) else r.text
                raise RuntimeError(f"Binance {r.status_code}: {msg}")
            return data

    async def ping(self) -> bool:
        try:
            await self._request("GET", "/api/v3/ping")
            return True
        except Exception:
            return False

    async def test_credentials(self) -> dict:
        await self.sync_time()
        acct = await self._request("GET", "/api/v3/account", signed=True)
        return {
            "ok": True,
            "can_trade": bool(acct.get("canTrade")),
            "can_withdraw": bool(acct.get("canWithdraw")),
            "can_deposit": bool(acct.get("canDeposit")),
            "account_type": acct.get("accountType"),
        }

    async def balances(self, assets: Optional[list[str]] = None) -> dict[str, str]:
        await self.sync_time()
        acct = await self._request("GET", "/api/v3/account", signed=True)
        want = {a.upper() for a in (assets or [])} if assets else None
        out: dict[str, str] = {}
        for bal in acct.get("balances") or []:
            asset = str(bal.get("asset") or "").upper()
            if want and asset not in want:
                continue
            free = float(bal.get("free") or 0)
            locked = float(bal.get("locked") or 0)
            total = free + locked
            if want or total > 0:
                # trim trailing zeros
                s = f"{total:.10f}".rstrip("0").rstrip(".")
                out[asset] = s or "0"
        return out

    async def ticker_price(self, symbol: str) -> float:
        data = await self._request(
            "GET", "/api/v3/ticker/price", params={"symbol": symbol.upper()}
        )
        return float(data.get("price") or 0)

    async def market_order(
        self,
        *,
        symbol: str,
        side: str,
        quantity: Optional[str] = None,
        quote_order_qty: Optional[str] = None,
    ) -> dict:
        await self.sync_time()
        side_u = side.strip().upper()
        if side_u not in ("BUY", "SELL"):
            raise ValueError("side 仅支持 BUY/SELL")
        params: dict[str, Any] = {
            "symbol": symbol.upper(),
            "side": side_u,
            "type": "MARKET",
            "newOrderRespType": "RESULT",
        }
        if quote_order_qty:
            params["quoteOrderQty"] = str(quote_order_qty)
        elif quantity:
            params["quantity"] = str(quantity)
        else:
            raise ValueError("需要 quantity 或 quoteOrderQty")
        return await self._request("POST", "/api/v3/order", params=params, signed=True)

    async def withdraw(
        self,
        *,
        coin: str,
        address: str,
        amount: str,
        network: str,
        address_tag: str = "",
    ) -> dict:
        await self.sync_time()
        params: dict[str, Any] = {
            "coin": coin.strip().upper(),
            "address": address.strip(),
            "amount": str(amount).strip(),
            "network": network.strip().upper(),
            "walletType": 0,
        }
        if address_tag.strip():
            params["addressTag"] = address_tag.strip()
        return await self._request(
            "POST", "/sapi/v1/capital/withdraw/apply", params=params, signed=True
        )


async def client_from_secrets(api_key: str, api_secret: str) -> BinanceClient:
    c = BinanceClient(api_key, api_secret)
    await c.sync_time()
    return c
