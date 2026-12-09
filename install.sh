#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run as root or with sudo.'; exit 1; }
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP=/opt/music-cutter
PORT=18787
DOMAIN="${DOMAIN:-}"
if [[ -n "$DOMAIN" && ! "$DOMAIN" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]]; then
  echo 'Invalid DOMAIN'; exit 1
fi
test -f "$SRC/app.py" && test -f "$SRC/templates/index.html" || { echo 'Clone the complete repository first.'; exit 1; }
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y python3 python3-venv ffmpeg curl unzip ca-certificates openssl iproute2
if [[ ! -f /etc/systemd/system/music-cutter.service ]] && ss -H -ltn "sport = :$PORT" | grep -q .; then echo "Port $PORT already in use"; exit 1; fi
id musiccutter >/dev/null 2>&1 || useradd --system --user-group --home-dir "$APP" --shell /usr/sbin/nologin musiccutter
install -d -m 755 "$APP" "$APP/templates"
install -d -o musiccutter -g musiccutter -m 700 "$APP/jobs"
install -m 644 "$SRC/app.py" "$APP/app.py"
install -m 644 "$SRC/templates/index.html" "$APP/templates/index.html"
python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -U 'yt-dlp[default]' flask gunicorn
if [[ ! -x "$APP/deno/bin/deno" ]]; then
  curl -fsSL https://deno.land/install.sh -o "$APP/deno-install.sh"
  DENO_INSTALL="$APP/deno" sh "$APP/deno-install.sh"
fi
"$APP/deno/bin/deno" --version
"$APP/venv/bin/python" -m py_compile "$APP/app.py"
if [[ ! -f "$APP/secret.env" ]]; then
  (umask 077; printf 'CUTTER_PASSWORD=%s\n' "$(openssl rand -hex 18)" > "$APP/secret.env")
fi
chmod 600 "$APP/secret.env"
cat > /etc/systemd/system/music-cutter.service <<EOF
[Unit]
Description=Private Music Cutter
After=network-online.target
Wants=network-online.target
[Service]
User=musiccutter
Group=musiccutter
WorkingDirectory=$APP
EnvironmentFile=$APP/secret.env
Environment=HOME=$APP/jobs
ExecStart=$APP/venv/bin/gunicorn --workers 1 --threads 4 --bind 127.0.0.1:$PORT app:app
Restart=on-failure
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$APP/jobs
UMask=0077
[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/music-cutter-cleanup.service <<EOF
[Unit]
Description=Remove old Music Cutter jobs
[Service]
Type=oneshot
User=musiccutter
ExecStart=/usr/bin/find $APP/jobs -mindepth 1 -maxdepth 1 -type d -name [0-9a-f]??????????????????????????????? -mmin +1440 -exec /usr/bin/rm -rf -- {} +
EOF
cat > /etc/systemd/system/music-cutter-cleanup.timer <<'EOF'
[Unit]
Description=Hourly Music Cutter cleanup
[Timer]
OnCalendar=hourly
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now music-cutter-cleanup.timer
systemctl enable music-cutter.service
systemctl restart music-cutter.service
PASSWORD=$(sed -n 's/^CUTTER_PASSWORD=//p' "$APP/secret.env")
READY=0
for i in {1..20}; do
  if curl -fsS -u "admin:$PASSWORD" "http://127.0.0.1:$PORT/" >/dev/null 2>&1; then READY=1; break; fi
  sleep 1
done
if [[ "$READY" != 1 ]]; then journalctl -u music-cutter.service -n 40 --no-pager; exit 1; fi
if [[ -n "$DOMAIN" ]]; then
  # Only configure Caddy when explicitly requested, and preserve existing configuration.
  if [[ -f /etc/caddy/Caddyfile && ! -f /etc/caddy/music-cutter-managed ]]; then
    echo 'Existing Caddy configuration found. No overwrite; configure reverse proxy manually.'; exit 1
  fi
  apt-get install -y caddy
  cat > /etc/caddy/Caddyfile <<EOF
$DOMAIN {
    reverse_proxy 127.0.0.1:$PORT
}
EOF
  touch /etc/caddy/music-cutter-managed
  caddy validate --config /etc/caddy/Caddyfile
  systemctl enable caddy
  systemctl restart caddy
  echo "Website: https://$DOMAIN (requires DNS and reachable ports 80/443)"
else
  echo "Website (via SSH tunnel): http://127.0.0.1:$PORT"
fi
printf '\nMUSIC CUTTER READY\nUsername: admin\nPassword: %s\n' "$PASSWORD"
