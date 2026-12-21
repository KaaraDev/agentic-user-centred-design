#!/usr/bin/env bash
# Runs on the server as user ahai whenever GitHub Actions deploys (forced command of the deploy key,
# installed as /opt/ahai-agent/bin/deploy.sh). Brings the code to origin/main and restarts the bot.
# var/ (live data), logs/ and .env are git-ignored and stay as they are.
# The output appears in the public Actions log: print no configuration values.
set -euo pipefail
APP=/opt/ahai-agent/app
VENV=/opt/ahai-agent/venv

cd "$APP"
git fetch --quiet origin main
git reset --quiet --hard origin/main
"$VENV/bin/pip" install --quiet --disable-pip-version-check -r requirements.txt
"$VENV/bin/python" -m compileall -q agent
echo "Code: $(git log -1 --format='%h %s')"

if ! grep -qE '^TELEGRAM_BOT_TOKEN=.+' .env 2>/dev/null; then
  echo "Kein TELEGRAM_BOT_TOKEN in $APP/.env: Code aktualisiert, Bot nicht gestartet."
  exit 0
fi

sudo /usr/bin/systemctl restart ahai-agent
sleep 8
if /usr/bin/systemctl is-active --quiet ahai-agent; then
  echo "Bot läuft."
else
  echo "Bot ist nicht gestartet. Auf dem Server: journalctl -u ahai-agent -n 50"
  exit 1
fi
