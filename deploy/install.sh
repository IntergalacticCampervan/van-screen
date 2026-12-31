#!/usr/bin/env bash
# Install or update van-display on the Pi. Run from a copy of this repo on the Pi:
#   sudo bash deploy/install.sh
# It touches nothing belonging to Mount Zoom: its own user, /opt/van-display, and one
# systemd unit.
set -euo pipefail

APP=/opt/van-display
USER_NAME=vandisplay
SRC="$(cd "$(dirname "$0")/.." && pwd)"

if [ "$(id -u)" -ne 0 ]; then
  echo "Run with sudo." >&2
  exit 1
fi

echo "== packages"
for pkg in python3-venv chromium bluez rsync; do
  dpkg -s "$pkg" >/dev/null 2>&1 || MISSING="${MISSING:-} $pkg"
done
if [ -n "${MISSING:-}" ]; then
  apt-get update
  # shellcheck disable=SC2086
  apt-get install -y $MISSING
fi

echo "== user"
getent group bluetooth >/dev/null || groupadd --system bluetooth
if ! id "$USER_NAME" >/dev/null 2>&1; then
  useradd --system --home-dir "$APP" --no-create-home --shell /usr/sbin/nologin --groups bluetooth "$USER_NAME"
fi

echo "== files -> $APP"
mkdir -p "$APP"
rsync -a --delete \
  --exclude .git --exclude .venv --exclude var --exclude .env \
  --exclude firmware/secrets.yaml --exclude firmware/.esphome --exclude '__pycache__' \
  "$SRC"/ "$APP"/
mkdir -p "$APP/var/home" "$APP/var/screens"

if [ ! -f "$APP/.env" ]; then
  echo "== creating $APP/.env (live mode). Add the Victron MACs and keys to it."
  sed -e 's/^VD_MODE=.*/VD_MODE=live/' \
      -e 's|^VD_CHROMIUM_PATH=.*|VD_CHROMIUM_PATH=/usr/bin/chromium|' \
      "$APP/.env.example" > "$APP/.env"
fi
chown -R "$USER_NAME:$USER_NAME" "$APP/var" "$APP/.env"
chmod 600 "$APP/.env"

echo "== python environment"
if [ ! -x "$APP/.venv/bin/python" ]; then
  python3 -m venv "$APP/.venv"
fi
"$APP/.venv/bin/pip" install --quiet --upgrade pip
"$APP/.venv/bin/pip" install --quiet "$APP"
# No `playwright install`: the Pi's own Chromium is used (VD_CHROMIUM_PATH).

echo "== systemd"
install -m 644 "$APP/deploy/van-display.service" /etc/systemd/system/van-display.service
systemctl daemon-reload
systemctl enable van-display.service
systemctl restart van-display.service

sleep 5
systemctl --no-pager --lines=5 status van-display.service || true
echo
curl -s -m 5 http://127.0.0.1:8090/healthz && echo || echo "Not answering yet: journalctl -u van-display -f"
