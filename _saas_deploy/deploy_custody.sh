#!/bin/bash
set -euo pipefail
SAAS=/opt/hummingbot-saas

if [ ! -d /tmp/hbot_upload/app ]; then
  echo "missing /tmp/hbot_upload"; exit 1
fi

rsync -a --delete --exclude data --exclude .env /tmp/hbot_upload/ "$SAAS/"
mkdir -p "$SAAS/data"

if [ ! -f "$SAAS/.env" ]; then
  echo "missing .env"; exit 1
fi

if ! grep -q '^CUSTODY_FERNET_KEY=' "$SAAS/.env"; then
  KEY=$(docker run --rm python:3.11-slim bash -c "pip install -q cryptography >/dev/null && python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'")
  echo "CUSTODY_FERNET_KEY=$KEY" >> "$SAAS/.env"
fi
grep -q '^CUSTODY_CHAIN=' "$SAAS/.env" || echo "CUSTODY_CHAIN=bsc" >> "$SAAS/.env"
grep -q '^BSC_RPC_URL=' "$SAAS/.env" || echo "BSC_RPC_URL=https://bsc-dataseed.binance.org/" >> "$SAAS/.env"
grep -q '^ETH_RPC_URL=' "$SAAS/.env" || echo "ETH_RPC_URL=https://cloudflare-eth.com" >> "$SAAS/.env"
grep -q '^BASE_RPC_URL=' "$SAAS/.env" || echo "BASE_RPC_URL=https://mainnet.base.org" >> "$SAAS/.env"
grep -q '^SOLANA_RPC_URL=' "$SAAS/.env" || echo "SOLANA_RPC_URL=https://api.mainnet-beta.solana.com" >> "$SAAS/.env"
grep -q '^BINANCE_API_URL=' "$SAAS/.env" || echo "BINANCE_API_URL=https://api.binance.com" >> "$SAAS/.env"
chmod 600 "$SAAS/.env"

# Point Gateway ethereum default network to BSC for Pancake
ETH_YML=/opt/hummingbot/gateway-files/conf/chains/ethereum.yml
if [ -f "$ETH_YML" ]; then
  python3 - <<'PY'
from pathlib import Path
p = Path("/opt/hummingbot/gateway-files/conf/chains/ethereum.yml")
t = p.read_text(encoding="utf-8")
if "defaultNetwork: bsc" not in t:
    t = t.replace("defaultNetwork: mainnet", "defaultNetwork: bsc", 1)
if "bsc" not in t.split("defaultNetworks:",1)[-1][:200]:
    t = t.replace(
        "defaultNetworks:\n  - mainnet\n  - base",
        "defaultNetworks:\n  - bsc\n  - mainnet\n  - base",
        1,
    )
p.write_text(t, encoding="utf-8")
print("ethereum.yml updated for bsc")
PY
  docker restart gateway >/dev/null || true
  sleep 3
fi

grep -q '^GATEWAY_URL=' "$SAAS/.env" || echo "GATEWAY_URL=http://host.docker.internal:15888" >> "$SAAS/.env"
grep -q '^BAK_URL=' "$SAAS/.env" || echo "BAK_URL=https://hummingbotbak.netpay.giize.com/api/ingest" >> "$SAAS/.env"
# Keep bak ingest token in sync with bak station (same host).
if [ -f /opt/hummingbot-bak/.env ]; then
  BAK_TOK=$(grep -E '^INGEST_TOKEN=' /opt/hummingbot-bak/.env | head -1 | cut -d= -f2- || true)
  if [ -n "${BAK_TOK:-}" ]; then
    if grep -qE '^BAK_INGEST_TOKEN=' "$SAAS/.env"; then
      sed -i "s|^BAK_INGEST_TOKEN=.*|BAK_INGEST_TOKEN=$BAK_TOK|" "$SAAS/.env"
    else
      echo "BAK_INGEST_TOKEN=$BAK_TOK" >> "$SAAS/.env"
    fi
  fi
fi
# Multi-domain bak identity: site_id + public host
PUBLIC_BASE_VAL=$(grep -E '^PUBLIC_BASE=' "$SAAS/.env" | head -1 | cut -d= -f2- | tr -d '\r' || true)
SITE_HOST=$(echo "${PUBLIC_BASE_VAL:-https://hummingbot.netpay.giize.com}" | sed -E 's#^https?://##; s#/.*$##')
SITE_ID=${SITE_HOST%%.*}
grep -qE '^BAK_SITE_HOST=' "$SAAS/.env" || echo "BAK_SITE_HOST=$SITE_HOST" >> "$SAAS/.env"
grep -qE '^BAK_SITE_ID=' "$SAAS/.env" || echo "BAK_SITE_ID=$SITE_ID" >> "$SAAS/.env"
grep -qE '^SHOW_ADMIN_HINT=' "$SAAS/.env" || echo "SHOW_ADMIN_HINT=1" >> "$SAAS/.env"

cd "$SAAS"
docker compose build
docker compose up -d
sleep 5
curl -sS -o /dev/null -w "home:%{http_code}\n" https://hummingbot.netpay.giize.com/
curl -sS -o /dev/null -w "terms:%{http_code}\n" https://hummingbot.netpay.giize.com/terms
curl -sS -o /dev/null -w "custody:%{http_code}\n" https://hummingbot.netpay.giize.com/custody
curl -sS https://hummingbot.netpay.giize.com/health; echo
docker logs hummingbot-saas --tail 30
echo CUSTODY_DEPLOY_DONE
