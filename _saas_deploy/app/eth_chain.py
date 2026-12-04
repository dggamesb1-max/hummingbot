"""Ethereum mainnet balance + incoming transfer detection via JSON-RPC."""
from __future__ import annotations

import os
from decimal import Decimal, getcontext
from typing import Any

import httpx

getcontext().prec = 50

# Tether USD (USDT) on Ethereum — 6 decimals
USDT_ETH = "0xdAC17F958D2ee523a2206206994597C13D831ec7"
TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
DEFAULT_RPC = "https://cloudflare-eth.com"


def _rpc_url() -> str:
    return os.getenv("ETH_RPC_URL", DEFAULT_RPC).strip() or DEFAULT_RPC


async def _rpc(method: str, params: list[Any]) -> Any:
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(_rpc_url(), json=payload)
        r.raise_for_status()
        data = r.json()
    if "error" in data:
        raise RuntimeError(str(data["error"]))
    return data.get("result")


def _pad_addr(addr: str) -> str:
    return "0x" + addr.lower().replace("0x", "").zfill(64)


def _hex_to_int(h: str | None) -> int:
    if not h or h == "0x":
        return 0
    return int(h, 16)


def _format_units(raw: int, decimals: int = 18) -> str:
    q = Decimal(raw) / (Decimal(10) ** decimals)
    s = f"{q.normalize():f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


async def get_eth_balance(address: str) -> str:
    raw = _hex_to_int(await _rpc("eth_getBalance", [address, "latest"]))
    return _format_units(raw, 18)


async def get_erc20_balance(token: str, address: str, decimals: int = 6) -> str:
    data = "0x70a08231" + address.lower().replace("0x", "").zfill(64)
    result = await _rpc(
        "eth_call",
        [{"to": token, "data": data}, "latest"],
    )
    return _format_units(_hex_to_int(result), decimals)


async def get_balances(address: str) -> dict[str, str]:
    eth = await get_eth_balance(address)
    usdt = await get_erc20_balance(USDT_ETH, address, 6)
    return {"ETH": eth, "USDT": usdt}


async def latest_block() -> int:
    return _hex_to_int(await _rpc("eth_blockNumber", []))


async def scan_usdt_deposits(
    address: str,
    from_block: int,
    to_block: int,
) -> list[dict[str, Any]]:
    """Return incoming USDT Transfer logs to address in [from_block, to_block]."""
    if to_block < from_block:
        return []
    chunk = 2000
    out: list[dict[str, Any]] = []
    topic_to = _pad_addr(address)
    cur = from_block
    while cur <= to_block:
        end = min(cur + chunk - 1, to_block)
        logs = await _rpc(
            "eth_getLogs",
            [
                {
                    "fromBlock": hex(cur),
                    "toBlock": hex(end),
                    "address": USDT_ETH,
                    "topics": [TRANSFER_TOPIC, None, topic_to],
                }
            ],
        )
        for lg in logs or []:
            topics = lg.get("topics") or []
            if len(topics) < 3:
                continue
            frm = "0x" + topics[1][-40:]
            amount = _format_units(_hex_to_int(lg.get("data")), 6)
            out.append(
                {
                    "tx_hash": lg.get("transactionHash"),
                    "block_number": _hex_to_int(lg.get("blockNumber")),
                    "asset": "USDT-ETH",
                    "amount": amount,
                    "from_address": frm,
                    "log_index": _hex_to_int(lg.get("logIndex")),
                }
            )
        cur = end + 1
    return out
