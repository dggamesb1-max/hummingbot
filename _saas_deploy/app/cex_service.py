"""CEX helpers: load credentials and Binance client."""
from __future__ import annotations

from . import binance_api, crypto_box, db


def has_binance(user_id: int) -> bool:
    return bool(db.get_cex_credentials(user_id, "binance"))


async def binance_client_for_user(user_id: int) -> binance_api.BinanceClient:
    row = db.get_cex_credentials(user_id, "binance")
    if not row:
        raise RuntimeError("请先绑定 Binance API")
    key = crypto_box.decrypt_text(row["api_key_enc"])
    secret = crypto_box.decrypt_text(row["api_secret_enc"])
    client = await binance_api.client_from_secrets(key, secret)
    return client


def masked_api_key(user_id: int) -> str:
    row = db.get_cex_credentials(user_id, "binance")
    if not row:
        return ""
    try:
        key = crypto_box.decrypt_text(row["api_key_enc"])
    except Exception:
        return "****"
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}…{key[-4:]}"
