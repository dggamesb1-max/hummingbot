#!/bin/bash
set -euo pipefail
DOMAIN=hummingbot.netpay.giize.com

rm -rf /opt/hummingbot-saas
mkdir -p /opt/hummingbot-saas/data
if [ -d /tmp/hummingbot-saas-src/_saas_deploy ]; then
  cp -a /tmp/hummingbot-saas-src/_saas_deploy/. /opt/hummingbot-saas/
else
  cp -a /tmp/hummingbot-saas-src/. /opt/hummingbot-saas/
fi
# remove accidental nested dir if copied
rm -rf /opt/hummingbot-saas/_saas_deploy /opt/hummingbot-saas/data/_saas_deploy || true
mkdir -p /opt/hummingbot-saas/data

head -6 /opt/hummingbot-saas/Dockerfile
grep bcrypt /opt/hummingbot-saas/requirements.txt

BEP_TOKEN=$(grep '^AUTH_TOKEN=' /opt/bepusdt/integration.env | cut -d= -f2-)
BEP_API=$(grep '^APP_URI=' /opt/bepusdt/integration.env | cut -d= -f2-)
if [ -f /root/.hummingbot_saas_admin_pass ]; then
  ADMIN_PASS=$(cat /root/.hummingbot_saas_admin_pass)
else
  ADMIN_PASS=$(openssl rand -base64 18 | tr -d '/+=' | head -c 16)
  echo "$ADMIN_PASS" > /root/.hummingbot_saas_admin_pass
  chmod 600 /root/.hummingbot_saas_admin_pass
fi
SESSION_SECRET=$(openssl rand -hex 24)

cat > /opt/hummingbot-saas/.env << EOF
APP_NAME=Hummingbot NetPay
PUBLIC_BASE=https://${DOMAIN}
SESSION_SECRET=${SESSION_SECRET}
ADMIN_EMAIL=admin@${DOMAIN}
ADMIN_PASSWORD=${ADMIN_PASS}
BEPUSDT_API=${BEP_API}
BEPUSDT_TOKEN=${BEP_TOKEN}
BEPUSDT_TRADE_TYPE=usdt.trc20
HBOT_DIR=/opt/hummingbot
HBOT_CONTAINER=hummingbot
HBOT_PASSWORD_FILE=/run/secrets/hbot_password
DOCKER_BIN=/usr/local/bin/docker
EOF
chmod 600 /opt/hummingbot-saas/.env

cd /opt/hummingbot-saas
docker compose build --no-cache
docker compose up -d
sleep 5
echo "docker in container:"
docker exec hummingbot-saas sh -c 'command -v docker; docker version --format "{{.Client.Version}}" || true'
echo "health:"
curl -sS "https://${DOMAIN}/health" || true
echo
curl -sS -o /dev/null -w "home:%{http_code}\n" "https://${DOMAIN}/"
curl -sS -o /dev/null -w "register:%{http_code}\n" "https://${DOMAIN}/register"
docker logs hummingbot-saas --tail 30
echo "ADMIN_EMAIL=admin@${DOMAIN}"
echo "ADMIN_PASS_FILE=/root/.hummingbot_saas_admin_pass"
echo "FIX_DONE"
