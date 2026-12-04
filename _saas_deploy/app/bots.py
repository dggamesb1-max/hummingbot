import asyncio
import os
import re
from pathlib import Path

HBOT_DIR = Path(os.getenv("HBOT_DIR", "/opt/hummingbot"))
CONTAINER = os.getenv("HBOT_CONTAINER", "hummingbot")
PASSWORD_FILE = os.getenv("HBOT_PASSWORD_FILE", "/run/secrets/hbot_password")
DOCKER = os.getenv("DOCKER_BIN", "/usr/local/bin/docker")


def _password() -> str:
    p = Path(PASSWORD_FILE)
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    return os.getenv("HBOT_PASSWORD", "")


def _safe_name(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.strip())[:32].strip("-")
    return s or "bot"


async def _run(cmd: list[str], timeout: int = 120) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, "", "timeout"
    return proc.returncode or 0, out.decode("utf-8", "ignore"), err.decode("utf-8", "ignore")


async def hbot(*args: str) -> tuple[int, str, str]:
    pw = _password()
    cmd = [
        DOCKER,
        "exec",
        "-e",
        f"HBOT_PASSWORD={pw}",
        CONTAINER,
        "hbot",
        *args,
    ]
    return await _run(cmd)


async def container_running() -> bool:
    code, out, _ = await _run(
        [DOCKER, "inspect", "-f", "{{.State.Running}}", CONTAINER], timeout=20
    )
    return code == 0 and out.strip().lower() == "true"


async def gateway_running() -> bool:
    code, out, _ = await _run(
        [DOCKER, "inspect", "-f", "{{.State.Running}}", "gateway"], timeout=20
    )
    return code == 0 and out.strip().lower() == "true"


async def create_paper_bot(user_id: int, display_name: str, trading_pair: str = "BTC-USDT"):
    slug = _safe_name(display_name)
    cfg = f"conf_u{user_id}_{slug}.yml"
    # create strategy config for paper trade
    code, out, err = await hbot(
        "create",
        "simple_pmm",
        "--name",
        cfg,
        "--set",
        "exchange=binance_paper_trade",
        "--set",
        f"trading_pair={trading_pair}",
    )
    if code != 0:
        # already exists is ok-ish
        if "already" not in (out + err).lower():
            raise RuntimeError((err or out or "create failed")[:500])
    return cfg


async def start_bot(config_file: str):
    # Single-engine install: replace any currently running bot.
    code, out, err = await hbot("start", config_file, "--replace")
    if code != 0:
        # fallback for older CLI without --replace
        if "already running" in (out + err).lower() or "unknown" in (out + err).lower():
            await stop_bot()
            code, out, err = await hbot("start", config_file)
        if code != 0:
            raise RuntimeError((err or out or "start failed")[:500])
    return out


async def stop_bot(config_file: str | None = None):
    # hbot stop stops the running bot in the container (one bot per install)
    args = ["stop"]
    code, out, err = await hbot(*args)
    if code != 0:
        raise RuntimeError((err or out or "stop failed")[:500])
    return out


async def bot_status_text() -> str:
    code, out, err = await hbot("status")
    return (out or err or "").strip() or f"exit={code}"
