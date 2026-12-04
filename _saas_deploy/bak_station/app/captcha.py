"""Self-hosted login captcha (SVG) + simple IP fail throttle."""
from __future__ import annotations

import secrets
import time
from html import escape
from typing import Any

from itsdangerous import BadSignature, URLSafeSerializer

_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_TTL_SEC = 600
_MAX_FAILS = 8
_FAIL_WINDOW_SEC = 900

# ip -> list[timestamps]
_fail_buckets: dict[str, list[float]] = {}


def _serializer(secret: str) -> URLSafeSerializer:
    return URLSafeSerializer(secret, salt="hbot-captcha-v1")


def issue_code(secret: str, *, length: int = 4) -> tuple[str, str]:
    """Return (plain_code, signed_token)."""
    code = "".join(secrets.choice(_CHARS) for _ in range(length))
    token = _serializer(secret).dumps({"c": code.lower(), "t": time.time()})
    return code, token


def verify_token(secret: str, token: str, user_input: str) -> bool:
    raw = (user_input or "").strip().lower()
    if not raw or not token:
        return False
    try:
        data = _serializer(secret).loads(token)
    except (BadSignature, Exception):
        return False
    if not isinstance(data, dict):
        return False
    issued = float(data.get("t") or 0)
    if time.time() - issued > _TTL_SEC:
        return False
    expect = str(data.get("c") or "")
    return bool(expect) and secrets.compare_digest(expect, raw)


def render_svg(code: str, *, width: int = 140, height: int = 44) -> str:
    """Lightweight distorted-text SVG; no Pillow dependency."""
    code = (code or "").upper()[:8]
    rng = secrets.SystemRandom()
    noise = []
    for _ in range(6):
        x1, y1 = rng.randint(0, width), rng.randint(0, height)
        x2, y2 = rng.randint(0, width), rng.randint(0, height)
        noise.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
            f'stroke="rgba(47,214,123,0.25)" stroke-width="1"/>'
        )
    letters = []
    n = max(len(code), 1)
    for i, ch in enumerate(code):
        x = 16 + i * (width - 28) / n
        y = rng.randint(28, 34)
        rot = rng.randint(-18, 18)
        letters.append(
            f'<text x="{x:.1f}" y="{y}" fill="#e7f3ec" font-size="22" '
            f'font-family="IBM Plex Mono, ui-monospace, monospace" '
            f'font-weight="700" transform="rotate({rot} {x:.1f} {y})">'
            f"{escape(ch)}</text>"
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="captcha">'
        f'<rect width="100%" height="100%" rx="10" fill="#0c1a15" stroke="#1e332b"/>'
        + "".join(noise)
        + "".join(letters)
        + "</svg>"
    )


def client_ip(request: Any) -> str:
    xf = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if xf:
        return xf[:80]
    if request.client and request.client.host:
        return str(request.client.host)[:80]
    return "unknown"


def _prune(ip: str, now: float) -> list[float]:
    cuts = [t for t in _fail_buckets.get(ip, []) if now - t <= _FAIL_WINDOW_SEC]
    _fail_buckets[ip] = cuts
    return cuts


def is_login_blocked(ip: str) -> bool:
    now = time.time()
    return len(_prune(ip, now)) >= _MAX_FAILS


def record_login_fail(ip: str) -> None:
    now = time.time()
    cuts = _prune(ip, now)
    cuts.append(now)
    _fail_buckets[ip] = cuts


def clear_login_fails(ip: str) -> None:
    _fail_buckets.pop(ip, None)


def fail_remaining(ip: str) -> int:
    left = _MAX_FAILS - len(_prune(ip, time.time()))
    return max(0, left)
