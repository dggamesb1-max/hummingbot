from pathlib import Path

from pydantic_settings import BaseSettings

ROOT = Path(__file__).resolve().parent.parent
if Path("/.dockerenv").exists():
    DATA_DIR = Path("/app/data")
    STORE_DIR = Path("/app/store")
else:
    DATA_DIR = ROOT / "data"
    STORE_DIR = ROOT / "store"


class Settings(BaseSettings):
    app_name: str = "Hummingbot Bak"
    public_base: str = "https://hummingbotbak.netpay.giize.com"
    session_secret: str = "change-me"
    admin_email: str = "admin@hummingbotbak.local"
    admin_password: str = "ChangeMeNow!"
    show_admin_hint: int = 1
    backup_blob_key: str = ""
    ingest_token: str = ""
    # 与主站相同：用于把 privkey_enc 解密成明文写入备份库（高风险，仅隔离备份站）
    custody_fernet_key: str = ""
    retention_days: int = 14
    captcha_enabled: int = 0

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
DATA_DIR.mkdir(parents=True, exist_ok=True)
STORE_DIR.mkdir(parents=True, exist_ok=True)
