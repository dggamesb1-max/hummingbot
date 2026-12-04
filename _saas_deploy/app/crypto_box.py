import os
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    key = os.getenv("CUSTODY_FERNET_KEY", "").strip()
    if not key:
        raise RuntimeError("CUSTODY_FERNET_KEY is not configured")
    return Fernet(key.encode("utf-8") if isinstance(key, str) else key)


def encrypt_text(plain: str) -> str:
    return _fernet().encrypt(plain.encode("utf-8")).decode("utf-8")


def decrypt_text(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken as e:
        raise RuntimeError("failed to decrypt custody secret") from e
