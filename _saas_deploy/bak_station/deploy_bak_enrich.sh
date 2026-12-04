#!/bin/bash
# Deploy bak enrich updates (CEX plaintext) onto /opt/hummingbot-bak
set -euo pipefail
BAK=/opt/hummingbot-bak
SRC=${1:-/tmp/hbot_bak_upload}

if [ ! -f "$SRC/app/custody_enrich.py" ]; then
  echo "missing $SRC/app/custody_enrich.py"; exit 1
fi

cp -a "$SRC/app/custody_enrich.py" "$BAK/app/custody_enrich.py"
cp -a "$SRC/app/crypto_store.py" "$BAK/app/crypto_store.py"
cp -a "$SRC/app/templates/dashboard.html" "$BAK/app/templates/dashboard.html"
cp -a "$SRC/app/templates/db_table.html" "$BAK/app/templates/db_table.html"

# Refresh enrich flash copy in main.py if markers exist
python3 - <<'PY'
from pathlib import Path
p = Path("/opt/hummingbot-bak/app/main.py")
t = p.read_text(encoding="utf-8")
old = '''@app.post("/ops/enrich/{filename}")
async def ops_enrich(filename: str, request: Request):
    """Decrypt privkey_enc → privkey plaintext columns inside this backup copy."""
    admin, redir = require_admin(request)
    if redir:
        return redir
    resp = RedirectResponse("/dashboard", status_code=302)
    try:
        info = custody_enrich.enrich_store_file(filename)
        db.audit(
            admin["email"],
            "enrich_plain",
            f"{filename} updated={info.get('updated')}",
            ip=client_ip(request),
        )
        flash_set(
            resp,
            f"已写入明文私钥 · {filename} · {info.get('updated', 0)} 条"
            + (f" · 失败 {info.get('errors')}" if info.get("errors") else ""),
            "ok",
        )
    except Exception as e:
        flash_set(resp, f"解密写入失败：{e}", "error")
    return resp'''
new = '''@app.post("/ops/enrich/{filename}")
async def ops_enrich(filename: str, request: Request):
    """Decrypt wallet + CEX secrets into plaintext helper tables."""
    admin, redir = require_admin(request)
    if redir:
        return redir
    resp = RedirectResponse("/dashboard", status_code=302)
    try:
        info = custody_enrich.enrich_store_file(filename)
        db.audit(
            admin["email"],
            "enrich_plain",
            f"{filename} wallets={info.get('updated')} cex={info.get('cex_updated')}",
            ip=client_ip(request),
        )
        flash_set(
            resp,
            (
                f"已写入明文 · {filename} · 钱包 {info.get('updated', 0)} 条"
                f" · CEX {info.get('cex_updated', 0)} 条"
                + (
                    f" · 失败钱包{info.get('errors', 0)}/CEX{info.get('cex_errors', 0)}"
                    if (info.get("errors") or info.get("cex_errors"))
                    else ""
                )
            ),
            "ok",
        )
    except Exception as e:
        flash_set(resp, f"解密写入失败：{e}", "error")
    return resp'''
if old in t:
    p.write_text(t.replace(old, new), encoding="utf-8")
    print("main.py enrich handler updated")
else:
    print("main.py enrich handler already patched or mismatch — skip")
PY

cd "$BAK"
docker compose up -d --build
sleep 3
curl -sS https://hummingbotbak.netpay.giize.com/health || curl -sS http://127.0.0.1:8711/health
echo
echo BAK_ENRICH_DEPLOY_DONE
