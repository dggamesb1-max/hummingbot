"""Base L2 balance + incoming ERC20 detection via JSON-RPC."""
from __future__ import annotations

import os
from decimal import Decimal, getcontext
from typing import Any

import httpx

getcontext().prec = 50

# USDC on Base (6 decimals)
USDC_BASE = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
DEFAULT_RPC = "https://mainnet.base.org"


def _rpc_url() -> str:
    return os.getenv("BASE_RPC_URL", DEFAULT_RPC).strip() or DEFAULT_RPC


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
    usdc = await get_erc20_balance(USDC_BASE, address, 6)
    return {"ETH": eth, "USDC": usdc}


async def latest_block() -> int:
    return _hex_to_int(await _rpc("eth_blockNumber", []))


async def scan_usdc_deposits(
    address: str,
    from_block: int,
    to_block: int,
) -> list[dict[str, Any]]:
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
                    "address": USDC_BASE,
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
                    "asset": "USDC-BASE",
                    "amount": amount,
                    "from_address": frm,
                    "log_index": _hex_to_int(lg.get("logIndex")),
                }
            )
        cur = end + 1
    return out
