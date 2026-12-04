#!/bin/bash
set -euo pipefail

DOMAIN=hummingbot.netpay.giize.com
SITE_ROOT=/www/wwwroot/${DOMAIN}
SAAS_DIR=/opt/hummingbot-saas
HBOT_DIR=/opt/hummingbot

echo "==> 1) Upgrade Hummingbot (Gateway + higher limits)"
cd "$HBOT_DIR"
HBOT_PASS=$(cat /root/.hummingbot_password)

cat > docker-compose.override.yml << EOF
services:
  hummingbot:
    command: ["tail", "-f", "/dev/null"]
    restart: unless-stopped
    mem_limit: 2560m
    cpus: "1.5"
    environment:
      - HBOT_PASSWORD=${HBOT_PASS}
  gateway:
    profiles: ["gateway"]
    restart: unless-stopped
    mem_limit: 768m
    cpus: "0.5"
    environment:
      - GATEWAY_PASSPHRASE=${HBOT_PASS}
      - DEV=true
EOF

echo 'COMPOSE_PROFILES=gateway' > .compose.env
set -a; . ./.compose.env; set +a
docker compose pull hummingbot gateway || docker compose pull
docker compose --profile gateway up -d
sleep 3
docker ps --filter name='hummingbot|gateway' --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'

echo "==> 2) Install SaaS portal"
mkdir -p "$SAAS_DIR"
rsync -a --delete /tmp/hummingbot-saas-src/ "$SAAS_DIR/"
mkdir -p "$SAAS_DIR/data"

# read bepusdt token
BEP_TOKEN=$(grep '^AUTH_TOKEN=' /opt/bepusdt/integration.env | cut -d= -f2-)
BEP_API=$(grep '^APP_URI=' /opt/bepusdt/integration.env | cut -d= -f2-)
ADMIN_PASS=$(openssl rand -base64 18 | tr -d '/+=' | head -c 16)
SESSION_SECRET=$(openssl rand -hex 24)

cat > "$SAAS_DIR/.env" << EOF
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
EOF
chmod 600 "$SAAS_DIR/.env"
echo "$ADMIN_PASS" > /root/.hummingbot_saas_admin_pass
chmod 600 /root/.hummingbot_saas_admin_pass

cd "$SAAS_DIR"
docker compose build
docker compose up -d

echo "==> 3) Nginx reverse proxy to SaaS"
mkdir -p "$SITE_ROOT" \
  "/www/server/panel/vhost/nginx/extension/${DOMAIN}" \
  "/www/server/panel/vhost/nginx/well-known"

# keep ACME well-known
cat > "/www/server/panel/vhost/nginx/well-known/${DOMAIN}.conf" << 'EOF'
location ^~ /.well-known/acme-challenge/ {
    allow all;
    default_type "text/plain";
    root /www/wwwroot/hummingbot.netpay.giize.com;
}
EOF

cat > "/www/server/panel/vhost/nginx/${DOMAIN}.conf" << EOF
server
{
    listen 80;
    listen 443 ssl;
    listen 443 quic;
    http2 on;
    server_name ${DOMAIN};
    root ${SITE_ROOT};
    include /www/server/panel/vhost/nginx/well-known/${DOMAIN}.conf;
    include /www/server/panel/vhost/nginx/extension/${DOMAIN}/*.conf;

    set \$isRedcert 1;
    if (\$server_port != 443) { set \$isRedcert 2; }
    if ( \$uri ~ /\.well-known/ ) { set \$isRedcert 1; }
    if (\$isRedcert != 1) { rewrite ^(/.*)\$ https://\$host\$1 permanent; }

    ssl_certificate    /www/server/panel/vhost/cert/${DOMAIN}/fullchain.pem;
    ssl_certificate_key    /www/server/panel/vhost/cert/${DOMAIN}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers EECDH+CHACHA20:EECDH+AES128:RSA+AES128:EECDH+AES256:RSA+AES256:!MD5;
    ssl_prefer_server_ciphers on;
    ssl_session_cache shared:SSL:10m;
    add_header Strict-Transport-Security "max-age=31536000";
    error_page 497 https://\$host\$request_uri;

    location / {
        proxy_pass http://127.0.0.1:8710;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120s;
    }
}
EOF

nginx -t && nginx -s reload

# status helper still useful
cat > /usr/local/bin/hummingbot-status-json << 'EOF'
#!/bin/bash
OUT=/www/wwwroot/hummingbot.netpay.giize.com/status.json
ENG=$(docker inspect -f '{{.State.Running}}' hummingbot 2>/dev/null || echo false)
GW=$(docker inspect -f '{{.State.Running}}' gateway 2>/dev/null || echo false)
SAAS=$(docker inspect -f '{{.State.Running}}' hummingbot-saas 2>/dev/null || echo false)
printf '{"running":%s,"gateway":%s,"saas":%s,"ts":%s}\n' \
  "$( [ "$ENG" = true ] && echo true || echo false )" \
  "$( [ "$GW" = true ] && echo true || echo false )" \
  "$( [ "$SAAS" = true ] && echo true || echo false )" \
  "$(date +%s)" > "$OUT"
chmod 644 "$OUT" 2>/dev/null || true
EOF
chmod +x /usr/local/bin/hummingbot-status-json
/usr/local/bin/hummingbot-status-json

echo "==> 4) Verify"
sleep 2
curl -sS -o /dev/null -w "HOME:%{http_code}\n" "https://${DOMAIN}/" || true
curl -sS "https://${DOMAIN}/health" || true
echo
echo "ADMIN_EMAIL=admin@${DOMAIN}"
echo "ADMIN_PASS_FILE=/root/.hummingbot_saas_admin_pass"
echo "DONE_FULL_SAAS"
