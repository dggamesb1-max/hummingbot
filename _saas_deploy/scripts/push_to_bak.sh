#!/bin/bash
# Run on the SaaS host (same machine OK). Dumps sqlite consistently and POSTs to bak ingest API.
# Snapshot includes custody_wallets + cex_credentials (Binance API enc).
# Bak enrich decrypts both into wallet_keys_plain / cex_keys_plain.
# Sends site_id / site_host for multi-domain bak list.
# Never sends CUSTODY_FERNET_KEY / .env.
set -euo pipefail

SAAS_DATA="${SAAS_DATA:-/opt/hummingbot-saas/data}"
SRC_DB="${SRC_DB:-$SAAS_DATA/saas.db}"
SAAS_ENV="${SAAS_ENV:-/opt/hummingbot-saas/.env}"
BAK_URL="${BAK_URL:-https://hummingbotbak.netpay.giize.com/api/ingest}"
INGEST_TOKEN="${INGEST_TOKEN:?set INGEST_TOKEN}"

site_host_from_env() {
  if [ -n "${BAK_SITE_HOST:-}" ]; then
    echo "$BAK_SITE_HOST"
    return
  fi
  if [ -f "$SAAS_ENV" ]; then
    local base
    base=$(grep -E '^PUBLIC_BASE=' "$SAAS_ENV" | head -1 | cut -d= -f2- | tr -d '\r' || true)
    if [ -n "$base" ]; then
      echo "$base" | sed -E 's#^https?://##; s#/.*$##'
      return
    fi
  fi
  echo "unknown"
}

SITE_HOST="$(site_host_from_env)"
if [ -n "${BAK_SITE_ID:-}" ]; then
  SITE_ID="$BAK_SITE_ID"
elif [ -f "$SAAS_ENV" ] && grep -qE '^BAK_SITE_ID=' "$SAAS_ENV"; then
  SITE_ID=$(grep -E '^BAK_SITE_ID=' "$SAAS_ENV" | head -1 | cut -d= -f2- | tr -d '\r')
else
  SITE_ID="${SITE_HOST%%.*}"
fi
SITE_ID=$(echo "$SITE_ID" | tr -cd 'A-Za-z0-9._-' | cut -c1-60)
[ -n "$SITE_ID" ] || SITE_ID="saas"

TMP="$(mktemp /tmp/saas-bak-XXXXXX.db)"
cleanup() { rm -f "$TMP"; }
trap cleanup EXIT

if [ ! -f "$SRC_DB" ]; then
  echo "missing db: $SRC_DB" >&2
  exit 1
fi

sqlite3 "$SRC_DB" ".backup '$TMP'"
sqlite3 "$TMP" "PRAGMA integrity_check;" | grep -qx "ok"

NOTE="host=$(hostname)-$(date -u +%Y%m%dT%H%M%SZ)·site=${SITE_ID}"
HTTP_CODE=$(curl -sS -o /tmp/bak_ingest_resp.json -w "%{http_code}" \
  -X POST "$BAK_URL" \
  -H "Authorization: Bearer $INGEST_TOKEN" \
  -F "file=@${TMP};filename=${SITE_ID}.db" \
  -F "note=${NOTE}" \
  -F "site_id=${SITE_ID}" \
  -F "site_host=${SITE_HOST}")

echo "http=$HTTP_CODE site_id=$SITE_ID site_host=$SITE_HOST body=$(cat /tmp/bak_ingest_resp.json)"
test "$HTTP_CODE" = "200"
