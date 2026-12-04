import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

DB_PATH = Path("/app/data/saas.db")


def utcnow():
    return datetime.now(timezone.utc)


def _conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


@contextmanager
def db():
    con = _conn()
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init_db():
    with db() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              email TEXT NOT NULL UNIQUE,
              password_hash TEXT NOT NULL,
              name TEXT NOT NULL,
              is_admin INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS plans (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              price_cny REAL NOT NULL,
              days INTEGER NOT NULL,
              max_bots INTEGER NOT NULL,
              allow_live INTEGER NOT NULL DEFAULT 0,
              description TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS subscriptions (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES users(id),
              plan_id TEXT NOT NULL REFERENCES plans(id),
              starts_at TEXT NOT NULL,
              ends_at TEXT NOT NULL,
              status TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS orders (
              id TEXT PRIMARY KEY,
              user_id INTEGER NOT NULL REFERENCES users(id),
              plan_id TEXT NOT NULL REFERENCES plans(id),
              amount_cny REAL NOT NULL,
              trade_id TEXT,
              payment_url TEXT,
              status TEXT NOT NULL,
              created_at TEXT NOT NULL,
              paid_at TEXT
            );
            CREATE TABLE IF NOT EXISTS bots (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES users(id),
              name TEXT NOT NULL,
              config_file TEXT NOT NULL UNIQUE,
              mode TEXT NOT NULL,
              status TEXT NOT NULL,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS custody_wallets (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
              chain TEXT NOT NULL,
              address TEXT NOT NULL UNIQUE,
              privkey_enc TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS withdraw_whitelist (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES users(id),
              chain TEXT NOT NULL,
              address TEXT NOT NULL,
              label TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL,
              UNIQUE(user_id, chain, address)
            );
            CREATE TABLE IF NOT EXISTS withdraw_requests (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES users(id),
              whitelist_id INTEGER NOT NULL REFERENCES withdraw_whitelist(id),
              asset TEXT NOT NULL,
              amount TEXT NOT NULL,
              status TEXT NOT NULL,
              note TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS custody_deposits (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES users(id),
              tx_hash TEXT NOT NULL,
              log_index INTEGER NOT NULL DEFAULT 0,
              asset TEXT NOT NULL,
              amount TEXT NOT NULL,
              from_address TEXT NOT NULL DEFAULT '',
              block_number INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL,
              UNIQUE(tx_hash, log_index, asset)
            );
            """
        )
        # migrate users.terms_accepted_at
        cols = [r[1] for r in con.execute("PRAGMA table_info(users)").fetchall()]
        if "terms_accepted_at" not in cols:
            con.execute("ALTER TABLE users ADD COLUMN terms_accepted_at TEXT")
        if "terms_version" not in cols:
            con.execute("ALTER TABLE users ADD COLUMN terms_version TEXT")
        wcols = [r[1] for r in con.execute("PRAGMA table_info(custody_wallets)").fetchall()]
        if "last_scan_block" not in wcols:
            con.execute(
                "ALTER TABLE custody_wallets ADD COLUMN last_scan_block INTEGER NOT NULL DEFAULT 0"
            )
        if "bnb_balance" not in wcols:
            con.execute("ALTER TABLE custody_wallets ADD COLUMN bnb_balance TEXT NOT NULL DEFAULT '0'")
        if "usdt_balance" not in wcols:
            con.execute(
                "ALTER TABLE custody_wallets ADD COLUMN usdt_balance TEXT NOT NULL DEFAULT '0'"
            )
        if "balances_updated_at" not in wcols:
            con.execute("ALTER TABLE custody_wallets ADD COLUMN balances_updated_at TEXT")
        if "gateway_bound" not in wcols:
            con.execute(
                "ALTER TABLE custody_wallets ADD COLUMN gateway_bound INTEGER NOT NULL DEFAULT 0"
            )
        if "gateway_bound_at" not in wcols:
            con.execute("ALTER TABLE custody_wallets ADD COLUMN gateway_bound_at TEXT")
        _migrate_custody_multi_address(con)
        wcols2 = [r[1] for r in con.execute("PRAGMA table_info(custody_wallets)").fetchall()]
        if wcols2 and "wallet_kind" not in wcols2:
            con.execute(
                "ALTER TABLE custody_wallets ADD COLUMN wallet_kind TEXT NOT NULL DEFAULT 'evm'"
            )
        if wcols2 and "eth_balance" not in wcols2:
            con.execute(
                "ALTER TABLE custody_wallets ADD COLUMN eth_balance TEXT NOT NULL DEFAULT '0'"
            )
        if wcols2 and "eth_usdt_balance" not in wcols2:
            con.execute(
                "ALTER TABLE custody_wallets ADD COLUMN eth_usdt_balance TEXT NOT NULL DEFAULT '0'"
            )
        if wcols2 and "eth_last_scan_block" not in wcols2:
            con.execute(
                "ALTER TABLE custody_wallets ADD COLUMN eth_last_scan_block INTEGER NOT NULL DEFAULT 0"
            )
        if wcols2 and "base_balance" not in wcols2:
            con.execute(
                "ALTER TABLE custody_wallets ADD COLUMN base_balance TEXT NOT NULL DEFAULT '0'"
            )
        if wcols2 and "base_usdc_balance" not in wcols2:
            con.execute(
                "ALTER TABLE custody_wallets ADD COLUMN base_usdc_balance TEXT NOT NULL DEFAULT '0'"
            )
        if wcols2 and "base_last_scan_block" not in wcols2:
            con.execute(
                "ALTER TABLE custody_wallets ADD COLUMN base_last_scan_block INTEGER NOT NULL DEFAULT 0"
            )
        if wcols2 and "sol_balance" not in wcols2:
            con.execute(
                "ALTER TABLE custody_wallets ADD COLUMN sol_balance TEXT NOT NULL DEFAULT '0'"
            )
        if wcols2 and "sol_usdc_balance" not in wcols2:
            con.execute(
                "ALTER TABLE custody_wallets ADD COLUMN sol_usdc_balance TEXT NOT NULL DEFAULT '0'"
            )
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS user_trading_prefs (
              user_id INTEGER PRIMARY KEY REFERENCES users(id),
              venue_id TEXT NOT NULL DEFAULT 'bsc_pancake',
              updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cex_credentials (
              user_id INTEGER NOT NULL REFERENCES users(id),
              exchange TEXT NOT NULL,
              api_key_enc TEXT NOT NULL,
              api_secret_enc TEXT NOT NULL,
              label TEXT NOT NULL DEFAULT '',
              allow_withdraw INTEGER NOT NULL DEFAULT 1,
              last_ok_at TEXT,
              last_error TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              PRIMARY KEY (user_id, exchange)
            );
            CREATE TABLE IF NOT EXISTS dex_strategies (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
              enabled INTEGER NOT NULL DEFAULT 0,
              base_token TEXT NOT NULL DEFAULT 'WBNB',
              quote_token TEXT NOT NULL DEFAULT 'USDT',
              side TEXT NOT NULL DEFAULT 'SELL',
              amount TEXT NOT NULL DEFAULT '0.001',
              interval_min INTEGER NOT NULL DEFAULT 60,
              max_per_day INTEGER NOT NULL DEFAULT 3,
              slippage_pct TEXT NOT NULL DEFAULT '2',
              last_run_at TEXT,
              runs_today INTEGER NOT NULL DEFAULT 0,
              runs_day TEXT,
              status TEXT NOT NULL DEFAULT 'idle',
              last_error TEXT NOT NULL DEFAULT '',
              updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS dex_trades (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES users(id),
              side TEXT NOT NULL,
              base_token TEXT NOT NULL,
              quote_token TEXT NOT NULL,
              amount_in TEXT NOT NULL,
              amount_out TEXT NOT NULL DEFAULT '',
              tx_hash TEXT NOT NULL DEFAULT '',
              status TEXT NOT NULL,
              detail TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS grid_strategies (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
              enabled INTEGER NOT NULL DEFAULT 0,
              base_token TEXT NOT NULL DEFAULT 'WBNB',
              quote_token TEXT NOT NULL DEFAULT 'USDT',
              lower_price TEXT NOT NULL,
              upper_price TEXT NOT NULL,
              grid_count INTEGER NOT NULL DEFAULT 5,
              quote_per_grid TEXT NOT NULL DEFAULT '5',
              interval_min INTEGER NOT NULL DEFAULT 5,
              max_per_day INTEGER NOT NULL DEFAULT 24,
              slippage_pct TEXT NOT NULL DEFAULT '2',
              levels_json TEXT NOT NULL DEFAULT '{}',
              last_price TEXT NOT NULL DEFAULT '',
              last_run_at TEXT,
              runs_today INTEGER NOT NULL DEFAULT 0,
              runs_day TEXT,
              status TEXT NOT NULL DEFAULT 'idle',
              last_error TEXT NOT NULL DEFAULT '',
              updated_at TEXT NOT NULL
            );
            """
        )
        dcols = [r[1] for r in con.execute("PRAGMA table_info(dex_strategies)").fetchall()]
        if dcols and "venue_id" not in dcols:
            con.execute(
                "ALTER TABLE dex_strategies ADD COLUMN venue_id TEXT NOT NULL DEFAULT 'bsc_pancake'"
            )
        gcols = [r[1] for r in con.execute("PRAGMA table_info(grid_strategies)").fetchall()]
        if gcols and "venue_id" not in gcols:
            con.execute(
                "ALTER TABLE grid_strategies ADD COLUMN venue_id TEXT NOT NULL DEFAULT 'bsc_pancake'"
            )
        plans = [
            (
                "starter",
                "Starter",
                198.0,
                30,
                1,
                0,
                "纸面交易 · 1 个机器人 · 适合验证策略",
            ),
            (
                "pro",
                "Pro",
                598.0,
                30,
                2,
                1,
                "实盘可用 · 2 个机器人 · 优先支持",
            ),
            (
                "elite",
                "Elite",
                1298.0,
                30,
                4,
                1,
                "实盘 · 4 个机器人 · Gateway DEX 通道",
            ),
        ]
        for p in plans:
            con.execute(
                """
                INSERT OR IGNORE INTO plans(id,name,price_cny,days,max_bots,allow_live,description)
                VALUES (?,?,?,?,?,?,?)
                """,
                p,
            )


def get_user_by_email(email: str):
    with db() as con:
        return con.execute("SELECT * FROM users WHERE email=?", (email.lower(),)).fetchone()


def get_user(uid: int):
    with db() as con:
        return con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()


def create_user(email: str, password_hash: str, name: str, is_admin: int = 0):
    with db() as con:
        cur = con.execute(
            "INSERT INTO users(email,password_hash,name,is_admin,created_at) VALUES (?,?,?,?,?)",
            (email.lower(), password_hash, name, is_admin, utcnow().isoformat()),
        )
        return cur.lastrowid


def set_user_password(user_id: int, password_hash: str) -> bool:
    with db() as con:
        cur = con.execute(
            "UPDATE users SET password_hash=? WHERE id=?",
            (password_hash, int(user_id)),
        )
        return cur.rowcount > 0


def list_plans():
    with db() as con:
        return con.execute("SELECT * FROM plans ORDER BY price_cny").fetchall()


def get_plan(plan_id: str):
    with db() as con:
        return con.execute("SELECT * FROM plans WHERE id=?", (plan_id,)).fetchone()


def active_subscription(user_id: int):
    now = utcnow().isoformat()
    with db() as con:
        return con.execute(
            """
            SELECT s.*, p.name AS plan_name, p.max_bots, p.allow_live
            FROM subscriptions s JOIN plans p ON p.id=s.plan_id
            WHERE s.user_id=? AND s.status='active' AND s.ends_at>?
            ORDER BY s.ends_at DESC LIMIT 1
            """,
            (user_id, now),
        ).fetchone()


def create_order(order_id: str, user_id: int, plan_id: str, amount: float):
    with db() as con:
        con.execute(
            """
            INSERT INTO orders(id,user_id,plan_id,amount_cny,status,created_at)
            VALUES (?,?,?,?, 'pending', ?)
            """,
            (order_id, user_id, plan_id, amount, utcnow().isoformat()),
        )


def update_order_payment(order_id: str, trade_id: str, payment_url: str):
    with db() as con:
        con.execute(
            "UPDATE orders SET trade_id=?, payment_url=? WHERE id=?",
            (trade_id, payment_url, order_id),
        )


def get_order(order_id: str):
    with db() as con:
        return con.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()


def mark_order_paid(order_id: str):
    with db() as con:
        order = con.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            return None
        if order["status"] == "paid":
            return order
        plan = con.execute("SELECT * FROM plans WHERE id=?", (order["plan_id"],)).fetchone()
        now = utcnow()
        # stack from current active end if exists
        cur = con.execute(
            """
            SELECT ends_at FROM subscriptions
            WHERE user_id=? AND status='active' AND ends_at>?
            ORDER BY ends_at DESC LIMIT 1
            """,
            (order["user_id"], now.isoformat()),
        ).fetchone()
        start = now
        if cur:
            try:
                start = datetime.fromisoformat(cur["ends_at"])
                if start.tzinfo is None:
                    start = start.replace(tzinfo=timezone.utc)
                if start < now:
                    start = now
            except Exception:
                start = now
        end = start + timedelta(days=int(plan["days"]))
        con.execute(
            "UPDATE orders SET status='paid', paid_at=? WHERE id=?",
            (now.isoformat(), order_id),
        )
        con.execute(
            """
            INSERT INTO subscriptions(user_id,plan_id,starts_at,ends_at,status,created_at)
            VALUES (?,?,?,?, 'active', ?)
            """,
            (
                order["user_id"],
                order["plan_id"],
                start.isoformat(),
                end.isoformat(),
                now.isoformat(),
            ),
        )
        return order


def list_user_bots(user_id: int):
    with db() as con:
        return con.execute(
            "SELECT * FROM bots WHERE user_id=? ORDER BY id DESC", (user_id,)
        ).fetchall()


def count_user_bots(user_id: int) -> int:
    with db() as con:
        row = con.execute(
            "SELECT COUNT(*) AS c FROM bots WHERE user_id=? AND status!='deleted'",
            (user_id,),
        ).fetchone()
        return int(row["c"])


def create_bot(user_id: int, name: str, config_file: str, mode: str):
    now = utcnow().isoformat()
    with db() as con:
        cur = con.execute(
            """
            INSERT INTO bots(user_id,name,config_file,mode,status,created_at,updated_at)
            VALUES (?,?,?,?, 'created', ?, ?)
            """,
            (user_id, name, config_file, mode, now, now),
        )
        return cur.lastrowid


def get_bot(bot_id: int, user_id: int | None = None):
    with db() as con:
        if user_id is None:
            return con.execute("SELECT * FROM bots WHERE id=?", (bot_id,)).fetchone()
        return con.execute(
            "SELECT * FROM bots WHERE id=? AND user_id=?", (bot_id, user_id)
        ).fetchone()


def set_bot_status(bot_id: int, status: str):
    with db() as con:
        con.execute(
            "UPDATE bots SET status=?, updated_at=? WHERE id=?",
            (status, utcnow().isoformat(), bot_id),
        )


def admin_stats():
    with db() as con:
        users = con.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        paid = con.execute(
            "SELECT COUNT(*) AS c FROM orders WHERE status='paid'"
        ).fetchone()["c"]
        active = con.execute(
            "SELECT COUNT(*) AS c FROM subscriptions WHERE status='active' AND ends_at>?",
            (utcnow().isoformat(),),
        ).fetchone()["c"]
        bots = con.execute(
            "SELECT COUNT(*) AS c FROM bots WHERE status!='deleted'"
        ).fetchone()["c"]
        return {"users": users, "paid_orders": paid, "active_subs": active, "bots": bots}


def list_users_admin():
    with db() as con:
        return con.execute(
            """
            SELECT u.id,u.email,u.name,u.is_admin,u.created_at,
                   u.terms_accepted_at,
                   (SELECT ends_at FROM subscriptions s
                    WHERE s.user_id=u.id AND s.status='active'
                    ORDER BY s.ends_at DESC LIMIT 1) AS sub_ends,
                   (SELECT address FROM custody_wallets w WHERE w.user_id=u.id AND w.is_active=1) AS custody_address
            FROM users u ORDER BY u.id DESC
            """
        ).fetchall()


TERMS_VERSION = "2026-12-04"


def accept_terms(user_id: int, version: str = TERMS_VERSION):
    with db() as con:
        con.execute(
            "UPDATE users SET terms_accepted_at=?, terms_version=? WHERE id=?",
            (utcnow().isoformat(), version, user_id),
        )


def has_accepted_terms(user) -> bool:
    if not user:
        return False
    try:
        return bool(user["terms_accepted_at"])
    except (KeyError, IndexError):
        return False


CUSTODY_ROTATE_COOLDOWN_DAYS = 7
CUSTODY_MAX_SLOTS = 5  # 1 main + up to 4 grace
CUSTODY_MAX_GRACE = CUSTODY_MAX_SLOTS - 1


def _migrate_custody_multi_address(con):
    """Allow multiple wallets per user; only one is_active=1 (partial unique index)."""
    wcols = [r[1] for r in con.execute("PRAGMA table_info(custody_wallets)").fetchall()]
    if not wcols:
        return
    if "is_active" not in wcols:
        con.execute(
            "ALTER TABLE custody_wallets ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1"
        )
    if "status" not in wcols:
        con.execute(
            "ALTER TABLE custody_wallets ADD COLUMN status TEXT NOT NULL DEFAULT 'active'"
        )
    if "retired_at" not in wcols:
        con.execute("ALTER TABLE custody_wallets ADD COLUMN retired_at TEXT")
    create_sql = con.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='custody_wallets'"
    ).fetchone()
    raw = (create_sql[0] if create_sql else "") or ""
    # Old schema had user_id UNIQUE — rebuild once
    if "user_id INTEGER NOT NULL UNIQUE" in raw.replace("  ", " "):
        con.executescript(
            """
            CREATE TABLE custody_wallets__new (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES users(id),
              chain TEXT NOT NULL,
              address TEXT NOT NULL UNIQUE,
              privkey_enc TEXT NOT NULL,
              created_at TEXT NOT NULL,
              last_scan_block INTEGER NOT NULL DEFAULT 0,
              bnb_balance TEXT NOT NULL DEFAULT '0',
              usdt_balance TEXT NOT NULL DEFAULT '0',
              balances_updated_at TEXT,
              gateway_bound INTEGER NOT NULL DEFAULT 0,
              gateway_bound_at TEXT,
              is_active INTEGER NOT NULL DEFAULT 1,
              status TEXT NOT NULL DEFAULT 'active',
              retired_at TEXT
            );
            INSERT INTO custody_wallets__new(
              id,user_id,chain,address,privkey_enc,created_at,last_scan_block,
              bnb_balance,usdt_balance,balances_updated_at,gateway_bound,gateway_bound_at,
              is_active,status,retired_at
            )
            SELECT id,user_id,chain,address,privkey_enc,created_at,
              COALESCE(last_scan_block,0), COALESCE(bnb_balance,'0'), COALESCE(usdt_balance,'0'),
              balances_updated_at, COALESCE(gateway_bound,0), gateway_bound_at,
              COALESCE(is_active,1), COALESCE(status,'active'), retired_at
            FROM custody_wallets;
            DROP TABLE custody_wallets;
            ALTER TABLE custody_wallets__new RENAME TO custody_wallets;
            """
        )
    con.execute("DROP INDEX IF EXISTS ux_custody_one_active")
    con.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_custody_one_active_kind
        ON custody_wallets(user_id, wallet_kind) WHERE is_active=1
        """
    )
    # inactive → grace (still depositable); then cap per user+kind
    con.execute(
        """
        UPDATE custody_wallets
        SET status='grace'
        WHERE is_active=0 AND COALESCE(status,'') IN ('','retired','active')
        """
    )
    pairs = con.execute(
        """
        SELECT DISTINCT user_id, COALESCE(wallet_kind,'evm') AS wk
        FROM custody_wallets WHERE is_active=0
        """
    ).fetchall()
    for row in pairs:
        _enforce_grace_cap(con, int(row[0]), CUSTODY_MAX_GRACE, wallet_kind=str(row[1]))


def _enforce_grace_cap(
    con, user_id: int, max_grace: int = CUSTODY_MAX_GRACE, *, wallet_kind: str = "evm"
):
    """Keep newest grace wallets; demote overflow to retired (no longer scanned)."""
    rows = con.execute(
        """
        SELECT id FROM custody_wallets
        WHERE user_id=? AND COALESCE(wallet_kind,'evm')=? AND is_active=0 AND status='grace'
        ORDER BY id DESC
        """,
        (user_id, wallet_kind),
    ).fetchall()
    for extra in rows[max_grace:]:
        con.execute(
            """
            UPDATE custody_wallets
            SET status='retired', retired_at=COALESCE(retired_at, ?)
            WHERE id=?
            """,
            (utcnow().isoformat(), extra["id"]),
        )


def get_custody_wallet(user_id: int, wallet_kind: str = "evm"):
    """Active (main) custody wallet for a wallet_kind (evm | solana)."""
    kind = (wallet_kind or "evm").strip() or "evm"
    with db() as con:
        row = con.execute(
            """
            SELECT * FROM custody_wallets
            WHERE user_id=? AND COALESCE(wallet_kind,'evm')=? AND is_active=1
            ORDER BY id DESC LIMIT 1
            """,
            (user_id, kind),
        ).fetchone()
        if row:
            return row
        if kind == "evm":
            # legacy fallback
            return con.execute(
                """
                SELECT * FROM custody_wallets
                WHERE user_id=? AND COALESCE(wallet_kind,'evm')='evm'
                ORDER BY id DESC LIMIT 1
                """,
                (user_id,),
            ).fetchone()
        return None


def list_custody_wallets(user_id: int, wallet_kind: str | None = None):
    with db() as con:
        if wallet_kind:
            return con.execute(
                """
                SELECT * FROM custody_wallets
                WHERE user_id=? AND COALESCE(wallet_kind,'evm')=?
                ORDER BY is_active DESC,
                  CASE status WHEN 'grace' THEN 0 WHEN 'active' THEN 0 ELSE 1 END,
                  id DESC
                """,
                (user_id, wallet_kind),
            ).fetchall()
        return con.execute(
            """
            SELECT * FROM custody_wallets
            WHERE user_id=?
            ORDER BY is_active DESC,
              CASE status WHEN 'grace' THEN 0 WHEN 'active' THEN 0 ELSE 1 END,
              id DESC
            """,
            (user_id,),
        ).fetchall()


def list_grace_custody_wallets(user_id: int, wallet_kind: str = "evm"):
    """Transitional addresses: still accept deposits / scanned."""
    with db() as con:
        return con.execute(
            """
            SELECT * FROM custody_wallets
            WHERE user_id=? AND COALESCE(wallet_kind,'evm')=?
              AND is_active=0 AND status='grace'
            ORDER BY id DESC
            """,
            (user_id, wallet_kind),
        ).fetchall()


def list_scannable_custody_wallets(user_id: int, wallet_kind: str = "evm"):
    """Main + grace (exclude fully retired)."""
    with db() as con:
        return con.execute(
            """
            SELECT * FROM custody_wallets
            WHERE user_id=? AND COALESCE(wallet_kind,'evm')=?
              AND (is_active=1 OR status='grace')
            ORDER BY is_active DESC, id DESC
            """,
            (user_id, wallet_kind),
        ).fetchall()


def list_retired_custody_wallets(user_id: int, within_days: int = 0):
    """Fully retired — not scanned. kept for history."""
    with db() as con:
        return con.execute(
            """
            SELECT * FROM custody_wallets
            WHERE user_id=? AND is_active=0 AND status='retired'
            ORDER BY id DESC
            """,
            (user_id,),
        ).fetchall()


def create_custody_wallet(
    user_id: int,
    chain: str,
    address: str,
    privkey_enc: str,
    *,
    wallet_kind: str = "evm",
):
    kind = (wallet_kind or "evm").strip() or "evm"
    with db() as con:
        existing = con.execute(
            """
            SELECT id FROM custody_wallets
            WHERE user_id=? AND COALESCE(wallet_kind,'evm')=? AND is_active=1
            """,
            (user_id, kind),
        ).fetchone()
        if existing:
            raise RuntimeError("该链主充值地址已存在，请使用「添加新地址」")
        cur = con.execute(
            """
            INSERT INTO custody_wallets(
              user_id,chain,address,privkey_enc,created_at,is_active,status,wallet_kind
            ) VALUES (?,?,?,?,?,1,'active',?)
            """,
            (user_id, chain, address, privkey_enc, utcnow().isoformat(), kind),
        )
        return cur.lastrowid


def _cooldown_left_days(created_at: str | None, cooldown_days: float, now: datetime) -> int:
    """Return remaining whole days if still in cooldown, else 0."""
    if cooldown_days <= 0 or not created_at:
        return 0
    try:
        t = datetime.fromisoformat(created_at)
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        age_days = (now - t).total_seconds() / 86400.0
        if age_days < float(cooldown_days):
            return max(1, int(cooldown_days - age_days + 0.999))
    except Exception:
        return 0
    return 0


def _grace_count(con, user_id: int, wallet_kind: str = "evm") -> int:
    return int(
        con.execute(
            """
            SELECT COUNT(*) AS c FROM custody_wallets
            WHERE user_id=? AND COALESCE(wallet_kind,'evm')=?
              AND is_active=0 AND status='grace'
            """,
            (user_id, wallet_kind),
        ).fetchone()["c"]
    )


def add_custody_wallet_slot(
    user_id: int,
    chain: str,
    address: str,
    privkey_enc: str,
    *,
    cooldown_days: int = CUSTODY_ROTATE_COOLDOWN_DAYS,
    wallet_kind: str = "evm",
) -> dict:
    """Add a new address as grace (not main). Cap keeps newest ≤ CUSTODY_MAX_GRACE."""
    kind = (wallet_kind or "evm").strip() or "evm"
    now = utcnow()
    with db() as con:
        active = con.execute(
            """
            SELECT * FROM custody_wallets
            WHERE user_id=? AND COALESCE(wallet_kind,'evm')=? AND is_active=1
            """,
            (user_id, kind),
        ).fetchone()
        if not active:
            raise RuntimeError("暂无主地址，请先生成")
        latest = con.execute(
            """
            SELECT created_at FROM custody_wallets
            WHERE user_id=? AND COALESCE(wallet_kind,'evm')=?
            ORDER BY id DESC LIMIT 1
            """,
            (user_id, kind),
        ).fetchone()
        left = _cooldown_left_days(
            (latest["created_at"] if latest else None), cooldown_days, now
        )
        if left:
            raise RuntimeError(f"添加冷却中，约 {left} 天后再试（冷却 {cooldown_days} 天）")
        cur = con.execute(
            """
            INSERT INTO custody_wallets(
              user_id,chain,address,privkey_enc,created_at,is_active,status,
              gateway_bound,wallet_kind
            ) VALUES (?,?,?,?,?,0,'grace',0,?)
            """,
            (user_id, chain, address, privkey_enc, now.isoformat(), kind),
        )
        _enforce_grace_cap(con, user_id, CUSTODY_MAX_GRACE, wallet_kind=kind)
        grace_n = _grace_count(con, user_id, kind)
        return {
            "new_id": cur.lastrowid,
            "new_address": address,
            "grace_count": grace_n,
            "main_address": active["address"],
            "wallet_kind": kind,
        }


def set_main_custody_wallet(user_id: int, wallet_id: int) -> dict:
    """Promote a grace wallet to main; old main → grace. Retired cannot be revived."""
    now = utcnow()
    with db() as con:
        target = con.execute(
            "SELECT * FROM custody_wallets WHERE id=? AND user_id=?",
            (wallet_id, user_id),
        ).fetchone()
        if not target:
            raise RuntimeError("地址不存在")
        kind = str(target["wallet_kind"] or "evm")
        if int(target["is_active"] or 0) == 1:
            raise RuntimeError("该地址已是主地址")
        if (target["status"] or "") != "grace":
            raise RuntimeError("仅「过渡」地址可设为主，已停用不可复活")
        active = con.execute(
            """
            SELECT * FROM custody_wallets
            WHERE user_id=? AND COALESCE(wallet_kind,'evm')=? AND is_active=1
            """,
            (user_id, kind),
        ).fetchone()
        if not active:
            raise RuntimeError("暂无主地址")
        if active["id"] == target["id"]:
            raise RuntimeError("该地址已是主地址")
        con.execute(
            """
            UPDATE custody_wallets
            SET is_active=0, status='grace', retired_at=?,
                gateway_bound=0, gateway_bound_at=NULL
            WHERE id=?
            """,
            (now.isoformat(), active["id"]),
        )
        con.execute(
            """
            UPDATE custody_wallets
            SET is_active=1, status='active', retired_at=NULL,
                gateway_bound=0, gateway_bound_at=NULL
            WHERE id=?
            """,
            (target["id"],),
        )
        _enforce_grace_cap(con, user_id, CUSTODY_MAX_GRACE, wallet_kind=kind)
        return {
            "old_id": active["id"],
            "old_address": active["address"],
            "new_id": target["id"],
            "new_address": target["address"],
            "grace_count": _grace_count(con, user_id, kind),
            "wallet_kind": kind,
        }


def rotate_custody_wallet(
    user_id: int,
    chain: str,
    address: str,
    privkey_enc: str,
    *,
    cooldown_days: int = CUSTODY_ROTATE_COOLDOWN_DAYS,
    wallet_kind: str = "evm",
) -> dict:
    """Compat: add slot then promote it to main (legacy one-shot rotate)."""
    added = add_custody_wallet_slot(
        user_id,
        chain,
        address,
        privkey_enc,
        cooldown_days=cooldown_days,
        wallet_kind=wallet_kind,
    )
    return set_main_custody_wallet(user_id, int(added["new_id"]))


def update_custody_balances(
    user_id: int,
    bnb: str,
    usdt: str,
    last_scan_block: int | None = None,
    *,
    wallet_id: int | None = None,
):
    with db() as con:
        where = (
            "id=?"
            if wallet_id
            else "user_id=? AND is_active=1 AND COALESCE(wallet_kind,'evm')='evm'"
        )
        key = wallet_id if wallet_id else user_id
        if last_scan_block is None:
            con.execute(
                f"""
                UPDATE custody_wallets
                SET bnb_balance=?, usdt_balance=?, balances_updated_at=?
                WHERE {where}
                """,
                (bnb, usdt, utcnow().isoformat(), key),
            )
        else:
            con.execute(
                f"""
                UPDATE custody_wallets
                SET bnb_balance=?, usdt_balance=?, balances_updated_at=?, last_scan_block=?
                WHERE {where}
                """,
                (bnb, usdt, utcnow().isoformat(), last_scan_block, key),
            )


def update_eth_custody_balances(
    user_id: int,
    eth: str,
    usdt: str,
    last_scan_block: int | None = None,
    *,
    wallet_id: int | None = None,
):
    with db() as con:
        where = "id=?" if wallet_id else "user_id=? AND is_active=1 AND COALESCE(wallet_kind,'evm')='evm'"
        key = wallet_id if wallet_id else user_id
        if last_scan_block is None:
            con.execute(
                f"""
                UPDATE custody_wallets
                SET eth_balance=?, eth_usdt_balance=?, balances_updated_at=?
                WHERE {where}
                """,
                (eth, usdt, utcnow().isoformat(), key),
            )
        else:
            con.execute(
                f"""
                UPDATE custody_wallets
                SET eth_balance=?, eth_usdt_balance=?, balances_updated_at=?, eth_last_scan_block=?
                WHERE {where}
                """,
                (eth, usdt, utcnow().isoformat(), last_scan_block, key),
            )


def update_base_custody_balances(
    user_id: int,
    eth: str,
    usdc: str,
    last_scan_block: int | None = None,
    *,
    wallet_id: int | None = None,
):
    with db() as con:
        where = "id=?" if wallet_id else "user_id=? AND is_active=1 AND COALESCE(wallet_kind,'evm')='evm'"
        key = wallet_id if wallet_id else user_id
        if last_scan_block is None:
            con.execute(
                f"""
                UPDATE custody_wallets
                SET base_balance=?, base_usdc_balance=?, balances_updated_at=?
                WHERE {where}
                """,
                (eth, usdc, utcnow().isoformat(), key),
            )
        else:
            con.execute(
                f"""
                UPDATE custody_wallets
                SET base_balance=?, base_usdc_balance=?, balances_updated_at=?, base_last_scan_block=?
                WHERE {where}
                """,
                (eth, usdc, utcnow().isoformat(), last_scan_block, key),
            )


def update_sol_custody_balances(
    user_id: int,
    sol: str,
    usdc: str,
    *,
    wallet_id: int | None = None,
):
    with db() as con:
        where = "id=?" if wallet_id else "user_id=? AND is_active=1 AND COALESCE(wallet_kind,'evm')='solana'"
        key = wallet_id if wallet_id else user_id
        con.execute(
            f"""
            UPDATE custody_wallets
            SET sol_balance=?, sol_usdc_balance=?, balances_updated_at=?
            WHERE {where}
            """,
            (sol, usdc, utcnow().isoformat(), key),
        )


def add_deposit(
    user_id: int,
    tx_hash: str,
    log_index: int,
    asset: str,
    amount: str,
    from_address: str,
    block_number: int,
) -> bool:
    """Insert deposit; return False if duplicate."""
    with db() as con:
        try:
            con.execute(
                """
                INSERT INTO custody_deposits(
                  user_id,tx_hash,log_index,asset,amount,from_address,block_number,created_at
                ) VALUES (?,?,?,?,?,?,?,?)
                """,
                (
                    user_id,
                    tx_hash,
                    log_index,
                    asset,
                    amount,
                    from_address,
                    block_number,
                    utcnow().isoformat(),
                ),
            )
            return True
        except sqlite3.IntegrityError:
            return False


def list_deposits(user_id: int, limit: int = 50):
    with db() as con:
        return con.execute(
            """
            SELECT * FROM custody_deposits
            WHERE user_id=?
            ORDER BY block_number DESC, id DESC
            LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()


def set_gateway_bound(user_id: int, bound: bool = True, *, wallet_kind: str = "evm"):
    kind = (wallet_kind or "evm").strip() or "evm"
    with db() as con:
        con.execute(
            """
            UPDATE custody_wallets
            SET gateway_bound=?, gateway_bound_at=?
            WHERE user_id=? AND COALESCE(wallet_kind,'evm')=? AND is_active=1
            """,
            (1 if bound else 0, utcnow().isoformat() if bound else None, user_id, kind),
        )


def get_user_venue_id(user_id: int) -> str:
    with db() as con:
        row = con.execute(
            "SELECT venue_id FROM user_trading_prefs WHERE user_id=?",
            (user_id,),
        ).fetchone()
        if row and row["venue_id"]:
            return str(row["venue_id"])
    return "bsc_pancake"


def set_user_venue_id(user_id: int, venue_id: str):
    now = utcnow().isoformat()
    with db() as con:
        con.execute(
            """
            INSERT INTO user_trading_prefs(user_id, venue_id, updated_at)
            VALUES (?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET venue_id=excluded.venue_id, updated_at=excluded.updated_at
            """,
            (user_id, venue_id, now),
        )


def get_dex_strategy(user_id: int):
    with db() as con:
        return con.execute(
            "SELECT * FROM dex_strategies WHERE user_id=?", (user_id,)
        ).fetchone()


def upsert_dex_strategy(
    user_id: int,
    *,
    enabled: int,
    base_token: str,
    quote_token: str,
    side: str,
    amount: str,
    interval_min: int,
    max_per_day: int,
    slippage_pct: str,
    venue_id: str = "bsc_pancake",
):
    now = utcnow().isoformat()
    with db() as con:
        cur = con.execute("SELECT id FROM dex_strategies WHERE user_id=?", (user_id,)).fetchone()
        if cur:
            con.execute(
                """
                UPDATE dex_strategies SET
                  enabled=?, base_token=?, quote_token=?, side=?, amount=?,
                  interval_min=?, max_per_day=?, slippage_pct=?, venue_id=?, updated_at=?,
                  status=CASE WHEN ?=1 THEN 'armed' ELSE 'idle' END,
                  last_error=''
                WHERE user_id=?
                """,
                (
                    enabled,
                    base_token,
                    quote_token,
                    side,
                    amount,
                    interval_min,
                    max_per_day,
                    slippage_pct,
                    venue_id,
                    now,
                    enabled,
                    user_id,
                ),
            )
        else:
            con.execute(
                """
                INSERT INTO dex_strategies(
                  user_id,enabled,base_token,quote_token,side,amount,interval_min,
                  max_per_day,slippage_pct,venue_id,status,updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    user_id,
                    enabled,
                    base_token,
                    quote_token,
                    side,
                    amount,
                    interval_min,
                    max_per_day,
                    slippage_pct,
                    venue_id,
                    "armed" if enabled else "idle",
                    now,
                ),
            )
        if enabled:
            con.execute(
                "UPDATE grid_strategies SET enabled=0, status='idle', updated_at=? WHERE user_id=?",
                (now, user_id),
            )


def list_enabled_dex_strategies():
    with db() as con:
        return con.execute(
            "SELECT * FROM dex_strategies WHERE enabled=1"
        ).fetchall()


def touch_dex_run(user_id: int, *, error: str = "", status: str = "ok"):
    now = utcnow()
    day = now.strftime("%Y-%m-%d")
    with db() as con:
        row = con.execute(
            "SELECT runs_today, runs_day FROM dex_strategies WHERE user_id=?",
            (user_id,),
        ).fetchone()
        runs = 0
        if row and row["runs_day"] == day:
            runs = int(row["runs_today"] or 0)
        if status == "ok":
            runs += 1
        con.execute(
            """
            UPDATE dex_strategies SET
              last_run_at=?, runs_today=?, runs_day=?, status=?, last_error=?, updated_at=?
            WHERE user_id=?
            """,
            (now.isoformat(), runs, day, status, error[:500], now.isoformat(), user_id),
        )


def add_dex_trade(
    user_id: int,
    side: str,
    base_token: str,
    quote_token: str,
    amount_in: str,
    amount_out: str,
    tx_hash: str,
    status: str,
    detail: str = "",
):
    with db() as con:
        con.execute(
            """
            INSERT INTO dex_trades(
              user_id,side,base_token,quote_token,amount_in,amount_out,tx_hash,status,detail,created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                user_id,
                side,
                base_token,
                quote_token,
                amount_in,
                amount_out,
                tx_hash,
                status,
                detail[:1000],
                utcnow().isoformat(),
            ),
        )


def list_dex_trades(user_id: int, limit: int = 30):
    with db() as con:
        return con.execute(
            """
            SELECT * FROM dex_trades WHERE user_id=?
            ORDER BY id DESC LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()


def list_grid_trades(user_id: int, limit: int = 12):
    with db() as con:
        return con.execute(
            """
            SELECT * FROM dex_trades
            WHERE user_id=? AND detail LIKE '[grid]%'
            ORDER BY id DESC LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()


def build_grid_levels(lower: float, upper: float, grid_count: int) -> dict[str, Any]:
    """Arithmetic grid: grid_count intervals → grid_count+1 prices; slots on lower grid_count lines."""
    n = int(grid_count)
    if n < 2 or n > 30:
        raise ValueError("格子数 2–30")
    if lower <= 0 or upper <= 0 or upper <= lower:
        raise ValueError("价格区间无效：需 upper > lower > 0")
    step = (upper - lower) / n
    prices = [round(lower + i * step, 10) for i in range(n + 1)]
    prices[-1] = round(upper, 10)
    slots = [{"i": i, "holding": False, "base_held": "0", "buy_price": ""} for i in range(n)]
    return {"prices": prices, "slots": slots}


def get_grid_strategy(user_id: int):
    with db() as con:
        return con.execute(
            "SELECT * FROM grid_strategies WHERE user_id=?", (user_id,)
        ).fetchone()


def parse_grid_levels(row) -> dict[str, Any]:
    if not row:
        return {}
    try:
        data = json.loads(row["levels_json"] or "{}")
        if isinstance(data, dict) and "prices" in data:
            return data
    except Exception:
        pass
    return {}


def upsert_grid_strategy(
    user_id: int,
    *,
    enabled: int,
    base_token: str,
    quote_token: str,
    lower_price: str,
    upper_price: str,
    grid_count: int,
    quote_per_grid: str,
    interval_min: int,
    max_per_day: int,
    slippage_pct: str,
    reset_levels: bool = True,
    venue_id: str = "bsc_pancake",
):
    now = utcnow().isoformat()
    lo = float(lower_price)
    hi = float(upper_price)
    levels = build_grid_levels(lo, hi, int(grid_count))
    levels_json = json.dumps(levels)
    with db() as con:
        cur = con.execute(
            "SELECT id, levels_json, lower_price, upper_price, grid_count FROM grid_strategies WHERE user_id=?",
            (user_id,),
        ).fetchone()
        if cur and not reset_levels:
            # keep inventory if range unchanged
            same = (
                str(cur["lower_price"]) == str(lower_price)
                and str(cur["upper_price"]) == str(upper_price)
                and int(cur["grid_count"]) == int(grid_count)
            )
            if same and cur["levels_json"]:
                levels_json = cur["levels_json"]
        if cur:
            con.execute(
                """
                UPDATE grid_strategies SET
                  enabled=?, base_token=?, quote_token=?, lower_price=?, upper_price=?,
                  grid_count=?, quote_per_grid=?, interval_min=?, max_per_day=?, slippage_pct=?,
                  levels_json=?, venue_id=?, updated_at=?,
                  status=CASE WHEN ?=1 THEN 'armed' ELSE 'idle' END,
                  last_error=''
                WHERE user_id=?
                """,
                (
                    enabled,
                    base_token,
                    quote_token,
                    str(lower_price),
                    str(upper_price),
                    int(grid_count),
                    quote_per_grid,
                    int(interval_min),
                    int(max_per_day),
                    slippage_pct,
                    levels_json,
                    venue_id,
                    now,
                    enabled,
                    user_id,
                ),
            )
        else:
            con.execute(
                """
                INSERT INTO grid_strategies(
                  user_id,enabled,base_token,quote_token,lower_price,upper_price,grid_count,
                  quote_per_grid,interval_min,max_per_day,slippage_pct,levels_json,venue_id,status,updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    user_id,
                    enabled,
                    base_token,
                    quote_token,
                    str(lower_price),
                    str(upper_price),
                    int(grid_count),
                    quote_per_grid,
                    int(interval_min),
                    int(max_per_day),
                    slippage_pct,
                    levels_json,
                    venue_id,
                    "armed" if enabled else "idle",
                    now,
                ),
            )
        if enabled:
            # avoid fighting the interval auto-swap
            con.execute(
                "UPDATE dex_strategies SET enabled=0, status='idle', updated_at=? WHERE user_id=?",
                (now, user_id),
            )


def set_grid_enabled(user_id: int, enabled: int, *, clear_error: bool = True):
    now = utcnow().isoformat()
    status = "armed" if enabled else "paused"
    with db() as con:
        if clear_error:
            con.execute(
                """
                UPDATE grid_strategies SET enabled=?, status=?, updated_at=?, last_error=''
                WHERE user_id=?
                """,
                (1 if enabled else 0, status, now, user_id),
            )
        else:
            con.execute(
                """
                UPDATE grid_strategies SET enabled=?, status=?, updated_at=?
                WHERE user_id=?
                """,
                (1 if enabled else 0, status, now, user_id),
            )
        if enabled:
            con.execute(
                "UPDATE dex_strategies SET enabled=0, status='idle', updated_at=? WHERE user_id=?",
                (now, user_id),
            )


def list_enabled_grid_strategies():
    with db() as con:
        return con.execute("SELECT * FROM grid_strategies WHERE enabled=1").fetchall()


def touch_grid_run(
    user_id: int,
    *,
    error: str = "",
    status: str = "ok",
    last_price: Optional[str] = None,
    levels: Optional[dict] = None,
    count_run: bool = True,
    bump_last_run: bool = True,
):
    now = utcnow()
    day = now.strftime("%Y-%m-%d")
    with db() as con:
        row = con.execute(
            "SELECT runs_today, runs_day FROM grid_strategies WHERE user_id=?",
            (user_id,),
        ).fetchone()
        runs = 0
        if row and row["runs_day"] == day:
            runs = int(row["runs_today"] or 0)
        if count_run and status == "ok":
            runs += 1
        fields = [
            "runs_today=?",
            "runs_day=?",
            "status=?",
            "last_error=?",
            "updated_at=?",
        ]
        vals: list[Any] = [
            runs,
            day,
            status,
            (error or "")[:500],
            now.isoformat(),
        ]
        if bump_last_run:
            fields.insert(0, "last_run_at=?")
            vals.insert(0, now.isoformat())
        if last_price is not None:
            fields.append("last_price=?")
            vals.append(str(last_price)[:64])
        if levels is not None:
            fields.append("levels_json=?")
            vals.append(json.dumps(levels))
        vals.append(user_id)
        con.execute(
            f"UPDATE grid_strategies SET {', '.join(fields)} WHERE user_id=?",
            vals,
        )


def get_cex_credentials(user_id: int, exchange: str = "binance"):
    with db() as con:
        return con.execute(
            """
            SELECT * FROM cex_credentials
            WHERE user_id=? AND exchange=?
            """,
            (user_id, exchange),
        ).fetchone()


def upsert_cex_credentials(
    user_id: int,
    *,
    exchange: str,
    api_key_enc: str,
    api_secret_enc: str,
    label: str = "",
    allow_withdraw: int = 1,
):
    now = utcnow().isoformat()
    with db() as con:
        con.execute(
            """
            INSERT INTO cex_credentials(
              user_id,exchange,api_key_enc,api_secret_enc,label,allow_withdraw,
              last_ok_at,last_error,created_at,updated_at
            ) VALUES (?,?,?,?,?,?,NULL,'',?,?)
            ON CONFLICT(user_id, exchange) DO UPDATE SET
              api_key_enc=excluded.api_key_enc,
              api_secret_enc=excluded.api_secret_enc,
              label=excluded.label,
              allow_withdraw=excluded.allow_withdraw,
              last_error='',
              updated_at=excluded.updated_at
            """,
            (
                user_id,
                exchange,
                api_key_enc,
                api_secret_enc,
                (label or "")[:40],
                1 if allow_withdraw else 0,
                now,
                now,
            ),
        )


def touch_cex_credentials(
    user_id: int,
    exchange: str = "binance",
    *,
    ok: bool = True,
    error: str = "",
):
    now = utcnow().isoformat()
    with db() as con:
        if ok:
            con.execute(
                """
                UPDATE cex_credentials
                SET last_ok_at=?, last_error='', updated_at=?
                WHERE user_id=? AND exchange=?
                """,
                (now, now, user_id, exchange),
            )
        else:
            con.execute(
                """
                UPDATE cex_credentials
                SET last_error=?, updated_at=?
                WHERE user_id=? AND exchange=?
                """,
                ((error or "")[:500], now, user_id, exchange),
            )


def delete_cex_credentials(user_id: int, exchange: str = "binance"):
    with db() as con:
        con.execute(
            "DELETE FROM cex_credentials WHERE user_id=? AND exchange=?",
            (user_id, exchange),
        )


def list_whitelist(user_id: int):
    with db() as con:
        return con.execute(
            "SELECT * FROM withdraw_whitelist WHERE user_id=? ORDER BY id DESC",
            (user_id,),
        ).fetchall()


def add_whitelist(user_id: int, chain: str, address: str, label: str = ""):
    with db() as con:
        cur = con.execute(
            """
            INSERT INTO withdraw_whitelist(user_id,chain,address,label,created_at)
            VALUES (?,?,?,?,?)
            """,
            (user_id, chain, address, label, utcnow().isoformat()),
        )
        return cur.lastrowid


def get_whitelist(item_id: int, user_id: int):
    with db() as con:
        return con.execute(
            "SELECT * FROM withdraw_whitelist WHERE id=? AND user_id=?",
            (item_id, user_id),
        ).fetchone()


def delete_whitelist(item_id: int, user_id: int):
    with db() as con:
        con.execute(
            "DELETE FROM withdraw_whitelist WHERE id=? AND user_id=?",
            (item_id, user_id),
        )


def create_withdraw_request(
    user_id: int,
    whitelist_id: int,
    asset: str,
    amount: str,
    *,
    status: str = "pending",
    note: str = "",
):
    now = utcnow().isoformat()
    with db() as con:
        cur = con.execute(
            """
            INSERT INTO withdraw_requests(user_id,whitelist_id,asset,amount,status,note,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            (
                user_id,
                whitelist_id,
                asset,
                amount,
                status,
                (note or "")[:500],
                now,
                now,
            ),
        )
        return cur.lastrowid


def list_withdraw_requests(user_id: int):
    with db() as con:
        return con.execute(
            """
            SELECT r.*, w.address AS to_address, w.label AS to_label
            FROM withdraw_requests r
            JOIN withdraw_whitelist w ON w.id=r.whitelist_id
            WHERE r.user_id=?
            ORDER BY r.id DESC
            """,
            (user_id,),
        ).fetchall()


def list_withdraw_requests_admin():
    with db() as con:
        return con.execute(
            """
            SELECT r.*, u.email, w.address AS to_address, w.label AS to_label, w.chain
            FROM withdraw_requests r
            JOIN users u ON u.id=r.user_id
            JOIN withdraw_whitelist w ON w.id=r.whitelist_id
            ORDER BY r.id DESC LIMIT 100
            """
        ).fetchall()


def set_withdraw_status(req_id: int, status: str, note: str = ""):
    with db() as con:
        con.execute(
            "UPDATE withdraw_requests SET status=?, note=?, updated_at=? WHERE id=?",
            (status, note, utcnow().isoformat(), req_id),
        )
