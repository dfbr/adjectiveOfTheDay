#!/usr/bin/env bash
# Install, update or remove Adjective of the Day on a Raspberry Pi (or any Debian-based box).
#
#   ./install.sh                install or re-install (safe to run repeatedly)
#   ./install.sh --mail         enter the Fastmail login and app password again
#   ./install.sh --update       git pull, then re-install and restart
#   ./install.sh --uninstall    remove the services (subscribers and settings are kept)
#
# Options:
#   --path /x       where nginx serves the site (default /adjectives)
#   --port N        local port for the app (default 8087, localhost only)
#   --time HH:MM    when the daily email goes out (default 07:00)
#   --no-apt        skip installing packages
#
# Run as the user that should own and run the service, not as root. sudo is used
# for the system parts. --path, --port and --time are remembered.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_USER="$(id -un)"
PYTHON=/usr/bin/python3
MODE=install; ASK_MAIL=0; APT=1; WEB_PATH=""; PORT=""; SEND_TIME=""

say()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31mxx\033[0m %s\n' "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --mail) ASK_MAIL=1 ;;
    --update) MODE=update ;;
    --uninstall) MODE=uninstall ;;
    --path) WEB_PATH="${2:?--path needs a value like /adjectives}"; shift ;;
    --port) PORT="${2:?--port needs a number}"; shift ;;
    --time) SEND_TIME="${2:?--time needs a value like 07:00}"; shift ;;
    --no-apt) APT=0 ;;
    -h|--help) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "Unknown option: $1 (see --help)" ;;
  esac
  shift
done

[[ $EUID -eq 0 ]] && die "Run this as your normal user, not root. It uses sudo where needed."
cd "$DIR"

if [[ $MODE == uninstall ]]; then
  say "Removing services"
  sudo systemctl disable --now adjectives-web.service adjectives-send.timer adjectives-update.timer 2>/dev/null || true
  sudo rm -f /etc/systemd/system/adjectives-web.service
  sudo rm -f /etc/systemd/system/adjectives-send.service
  sudo rm -f /etc/systemd/system/adjectives-send.timer
  sudo rm -f /etc/systemd/system/adjectives-update.service
  sudo rm -f /etc/systemd/system/adjectives-update.timer
  sudo rm -f /etc/pi-index.d/adjectives.toml
  sudo rm -f /etc/nginx/pi-locations/adjectives.conf
  sudo nginx -t 2>/dev/null && sudo systemctl reload nginx
  sudo systemctl daemon-reload
  say "Removed. Subscribers and settings are still in $DIR/instance."
  exit 0
fi

if [[ $MODE == update ]]; then
  say "Pulling latest code"
  git pull --ff-only
  exec "$DIR/install.sh" --no-apt
fi

# ------------------------------------------------------------------ packages
if [[ $APT -eq 1 ]]; then
  missing=()
  "$PYTHON" -c "import flask" 2>/dev/null || missing+=(python3-flask)
  "$PYTHON" -c "import gunicorn" 2>/dev/null || missing+=(python3-gunicorn)
  command -v nginx >/dev/null || [[ -x /usr/sbin/nginx ]] || missing+=(nginx)
  command -v git >/dev/null || missing+=(git)
  if [[ ${#missing[@]} -gt 0 ]]; then
    say "Installing packages: ${missing[*]}"
    sudo apt-get update -qq
    sudo apt-get install -y -qq "${missing[@]}"
  fi
fi
"$PYTHON" -c 'import sys, flask, gunicorn; sys.exit(sys.version_info < (3, 11))' \
  || die "Needs Python 3.11 or newer with python3-flask and python3-gunicorn (Raspberry Pi OS Bookworm or later)."

# ------------------------------------------------------------------ settings
mkdir -p instance
chmod 700 instance
TS_NAME=""
if command -v tailscale >/dev/null; then
  TS_NAME="$(tailscale status --json 2>/dev/null | "$PYTHON" -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null || true)"
fi

setting() { "$PYTHON" -c 'import sys,tomllib,pathlib
p = pathlib.Path("instance/config.toml")
print((tomllib.loads(p.read_text()) if p.exists() else {}).get(sys.argv[1], sys.argv[2]))' "$1" "$2"; }

WEB_PATH="${WEB_PATH:-$(setting WEB_PATH /adjectives)}"; WEB_PATH="/${WEB_PATH#/}"; WEB_PATH="${WEB_PATH%/}"
PORT="${PORT:-$(setting PORT 8087)}"
SEND_TIME="${SEND_TIME:-$(setting SEND_TIME 07:00)}"
[[ $WEB_PATH =~ ^/[A-Za-z0-9._-]+$ ]] || die "--path must look like /adjectives"
[[ $PORT =~ ^[0-9]+$ ]] || die "--port must be a number"
[[ $SEND_TIME =~ ^([01][0-9]|2[0-3]):[0-5][0-9]$ ]] || die "--time must look like 07:00"

if ! systemctl is-active --quiet adjectives-web.service &&
   "$PYTHON" -c 'import socket,sys; s=socket.socket(); s.settimeout(2); sys.exit(s.connect_ex(("127.0.0.1", int(sys.argv[1]))) != 0)' "$PORT"; then
  die "Port $PORT is already used by something else. Choose another with --port."
fi

MAIL_USERNAME="$(setting MAIL_USERNAME "")"; MAIL_PASSWORD="$(setting MAIL_PASSWORD "")"
if [[ $ASK_MAIL -eq 1 || -z $MAIL_PASSWORD ]]; then
  if [[ -t 0 ]]; then
    echo
    echo "Email is sent through Fastmail and needs an app password with SMTP access"
    echo "(Fastmail settings, under Privacy & Security)."
    echo "The username is your main Fastmail login, not adjectives@dfbr.co.uk."
    read -rp  "Fastmail username: " MAIL_USERNAME
    read -rsp "App password (hidden): " MAIL_PASSWORD; echo
    MAIL_PASSWORD="${MAIL_PASSWORD// /}"
  else
    warn "No email login set. Run ./install.sh --mail in a terminal to add it."
  fi
fi

say "Writing instance/config.toml"
BASE_URL="https://${TS_NAME:-$(hostname)}$WEB_PATH"
( umask 077
  MAIL_USERNAME="$MAIL_USERNAME" MAIL_PASSWORD="$MAIL_PASSWORD" \
  "$PYTHON" - "$BASE_URL" "$WEB_PATH" "$PORT" "$SEND_TIME" <<'EOF'
import json, os, pathlib, sys, tomllib
path = pathlib.Path("instance/config.toml")
cfg = tomllib.loads(path.read_text()) if path.exists() else {}
cfg.update(BASE_URL=sys.argv[1], WEB_PATH=sys.argv[2], PORT=int(sys.argv[3]), SEND_TIME=sys.argv[4],
           MAIL_USERNAME=os.environ["MAIL_USERNAME"], MAIL_PASSWORD=os.environ["MAIL_PASSWORD"])
lines = ["# Settings for this machine, updated by install.sh. Not in git: it holds the app password."]
lines += [f"{k} = {json.dumps(v)}" for k, v in cfg.items()]
path.write_text("\n".join(lines) + "\n")
EOF
)
chmod 600 instance/config.toml

# ------------------------------------------------------------------ systemd
say "Installing systemd units"
HARDENING="Environment=PYTHONDONTWRITEBYTECODE=1
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths=$DIR/instance
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes"

sudo tee /etc/systemd/system/adjectives-web.service >/dev/null <<EOF
[Unit]
Description=Adjective of the Day: website
After=network.target

[Service]
User=$RUN_USER
WorkingDirectory=$DIR
ExecStart=$PYTHON -m gunicorn --bind 127.0.0.1:$PORT --workers 1 --threads 2 --timeout 120 --worker-tmp-dir /dev/shm app:create_app()
Restart=on-failure
RestartSec=5
MemoryMax=128M
$HARDENING

[Install]
WantedBy=multi-user.target
EOF

# If the network or Fastmail is down, try again every 15 minutes for most of the day.
sudo tee /etc/systemd/system/adjectives-send.service >/dev/null <<EOF
[Unit]
Description=Adjective of the Day: send the daily email
Wants=network-online.target
After=network-online.target time-sync.target
StartLimitIntervalSec=16h
StartLimitBurst=60

[Service]
Type=oneshot
User=$RUN_USER
WorkingDirectory=$DIR
ExecStart=$PYTHON -m flask --app app send-daily
Restart=on-failure
RestartSec=15min
$HARDENING
EOF

sudo tee /etc/systemd/system/adjectives-send.timer >/dev/null <<EOF
[Unit]
Description=Adjective of the Day: daily email at $SEND_TIME

[Timer]
OnCalendar=*-*-* $SEND_TIME
Persistent=true

[Install]
WantedBy=timers.target
EOF

# Nightly update from GitHub. The update runs as $RUN_USER; only the fixed restart command
# (the + line) runs as root.
sudo tee /etc/systemd/system/adjectives-update.service >/dev/null <<EOF
[Unit]
Description=Adjective of the Day: update from GitHub
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=6h
StartLimitBurst=4

[Service]
Type=oneshot
User=$RUN_USER
WorkingDirectory=$DIR
ExecStart=$PYTHON $DIR/update.py
ExecStartPost=+/usr/bin/systemctl try-restart adjectives-web.service
Restart=on-failure
RestartSec=30min
Nice=10
$HARDENING
ReadWritePaths=$DIR
EOF

sudo tee /etc/systemd/system/adjectives-update.timer >/dev/null <<EOF
[Unit]
Description=Adjective of the Day: nightly update from GitHub

[Timer]
OnCalendar=*-*-* 04:20
RandomizedDelaySec=10min
Persistent=true

[Install]
WantedBy=timers.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable adjectives-web.service adjectives-send.timer adjectives-update.timer >/dev/null
sudo systemctl restart adjectives-web.service adjectives-send.timer adjectives-update.timer

# ------------------------------------------------------------------ nginx
say "Publishing through nginx at $WEB_PATH/"
sudo mkdir -p /etc/nginx/pi-locations
sudo tee /etc/nginx/pi-locations/adjectives.conf >/dev/null <<EOF
# Written by $DIR/install.sh: re-run it to change this file.
location = $WEB_PATH { return 301 $WEB_PATH/; }
location $WEB_PATH/ {
    # Tailnet only: just requests from this machine (tailscale serve) get in.
    allow 127.0.0.1;
    allow ::1;
    deny all;
    proxy_pass http://127.0.0.1:$PORT/;
    proxy_read_timeout 120s;
    proxy_set_header Host \$http_host;
    proxy_set_header X-Forwarded-Host \$http_host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-For \$remote_addr;
    proxy_set_header X-Forwarded-Prefix $WEB_PATH;
}
EOF
NGINX_HINT=0
if ! sudo nginx -t 2>/dev/null; then
  warn "nginx rejected the configuration; see: sudo nginx -t"
elif sudo nginx -T 2>/dev/null | grep "include /etc/nginx/pi-locations/\*\.conf" >/dev/null; then
  sudo systemctl reload nginx
else
  NGINX_HINT=1
fi

# ------------------------------------------------------------------ pi-index
say "Registering with the Pi status page (/etc/pi-index.d)"
sudo mkdir -p /etc/pi-index.d
sudo tee /etc/pi-index.d/adjectives.toml >/dev/null <<EOF
name = "Adjective of the Day"
description = "A new adjective every day, on the web and by email."
repo = "https://github.com/dfbr/adjectiveOfTheDay"
units = ["adjectives-web.service", "adjectives-send.timer", "adjectives-update.timer"]

[[links]]
label = "Website"
url = "$BASE_URL/"
EOF

say "Waiting for the website to start"
UP=0
for _ in {1..30}; do  # a Pi Zero takes a while to start Python
  if "$PYTHON" -c 'import sys,urllib.request as u; u.urlopen("http://127.0.0.1:"+sys.argv[1]+"/", timeout=5)' "$PORT" 2>/dev/null; then UP=1; break; fi
  sleep 2
done
[[ $UP -eq 1 ]] || die "The website didn't start: journalctl -u adjectives-web.service -n 50"

cat <<EOF

Done.
  Website:      $BASE_URL/
  Daily email:  $SEND_TIME ($(date +%Z))
  Updates:      nightly from GitHub, around 04:20
  Test email:   python3 -m flask --app app send-test you@example.com
  Logs:         journalctl -u 'adjectives-*' -f
EOF
if [[ $NGINX_HINT -eq 1 ]]; then
  cat <<EOF

  One more step, once for all projects: nginx doesn't include /etc/nginx/pi-locations/ yet.
  Add this line inside the server { } block that Tailscale forwards to:

      include /etc/nginx/pi-locations/*.conf;

  Then run:  sudo nginx -t && sudo systemctl reload nginx
EOF
fi
