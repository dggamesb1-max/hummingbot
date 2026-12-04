#!/bin/bash
# Deploy bak multi-site identity (site_id / site_host + dashboard filter).
set -euo pipefail
BAK=/opt/hummingbot-bak
SRC=${1:-/tmp/hbot_bak_upload}

for f in app/db.py app/crypto_store.py app/main.py app/templates/dashboard.html; do
  if [ ! -f "$SRC/$f" ]; then
    echo "missing $SRC/$f"; exit 1
  fi
done

cp -a "$SRC/app/db.py" "$BAK/app/db.py"
cp -a "$SRC/app/crypto_store.py" "$BAK/app/crypto_store.py"
cp -a "$SRC/app/main.py" "$BAK/app/main.py"
cp -a "$SRC/app/templates/dashboard.html" "$BAK/app/templates/dashboard.html"
if [ -f "$SRC/app/custody_enrich.py" ]; then
  cp -a "$SRC/app/custody_enrich.py" "$BAK/app/custody_enrich.py"
fi
if [ -f "$SRC/scripts/push_from_saas.sh" ]; then
  cp -a "$SRC/scripts/push_from_saas.sh" "$BAK/scripts/push_from_saas.sh"
  chmod +x "$BAK/scripts/push_from_saas.sh"
  cp -a "$BAK/scripts/push_from_saas.sh" /usr/local/bin/hummingbot-bak-push.sh
  chmod +x /usr/local/bin/hummingbot-bak-push.sh
fi

cd "$BAK"
docker compose up -d --build
sleep 3
curl -sS https://hummingbotbak.netpay.giize.com/health || curl -sS http://127.0.0.1:8711/health
echo
echo BAK_SITE_DEPLOY_DONE
