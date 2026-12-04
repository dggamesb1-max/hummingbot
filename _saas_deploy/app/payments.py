import hashlib
from typing import Any

import httpx


def sign(params: dict[str, Any], token: str) -> str:
    items = []
    for k in sorted(params.keys()):
        if k == "signature":
            continue
        v = params[k]
        if v is None or v == "":
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        items.append(f"{k}={v}")
    raw = "&".join(items) + token
    return hashlib.md5(raw.encode("utf-8")).hexdigest().lower()


def verify_callback(payload: dict[str, Any], token: str) -> bool:
    sig = str(payload.get("signature") or "")
    check = {k: v for k, v in payload.items() if k != "signature"}
    return sig == sign(check, token)


async def create_transaction(
    *,
    api_base: str,
    token: str,
    order_id: str,
    amount_cny: float,
    name: str,
    notify_url: str,
    redirect_url: str,
    trade_type: str = "usdt.trc20",
    timeout: int = 1800,
) -> dict[str, Any]:
    body = {
        "order_id": order_id,
        "amount": float(amount_cny),
        "fiat": "CNY",
        "trade_type": trade_type,
        "name": name,
        "notify_url": notify_url,
        "redirect_url": redirect_url,
        "timeout": timeout,
    }
    body["signature"] = sign(body, token)
    url = api_base.rstrip("/") + "/api/v1/order/create-transaction"
    async with httpx.AsyncClient(timeout=30.0, verify=True) as client:
        r = await client.post(url, json=body)
        r.raise_for_status()
        data = r.json()
    if int(data.get("status_code", 0)) != 200:
        raise RuntimeError(data.get("message") or "create-transaction failed")
    return data["data"]
