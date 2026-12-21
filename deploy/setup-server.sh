#!/usr/bin/env bash
# One-time server setup (Ubuntu, as root). Afterwards every push to main deploys via GitHub Actions.
#   bash setup-server.sh "<public key of the deploy key>"
set -euo pipefail
REPO=https://github.com/KaaraDev/agentic-user-centred-design.git
BASE=/opt/ahai-agent
PUBKEY=${1:?public deploy key as first argument}
SRC=${SRC:-$BASE/app/deploy}   # where deploy.sh and the unit come from (default: the checkout)

apt-get install -y -qq git python3-venv >/dev/null
id ahai >/dev/null 2>&1 || useradd --system --home-dir "$BASE" --shell /bin/bash ahai
install -d -o ahai -g ahai "$BASE"
[ -d "$BASE/app/.git" ] || sudo -u ahai git clone --quiet "$REPO" "$BASE/app"
[ -d "$BASE/venv" ] || sudo -u ahai python3 -m venv "$BASE/venv"
sudo -u ahai "$BASE/venv/bin/pip" install --quiet --disable-pip-version-check -r "$BASE/app/requirements.txt"
sudo -u ahai install -d "$BASE/app/var" "$BASE/app/logs"
if [ ! -f "$BASE/app/.env" ]; then
  sudo -u ahai cp "$BASE/app/.env.example" "$BASE/app/.env"
  chmod 600 "$BASE/app/.env"
fi

# deploy script outside the checkout, so a deployment never rewrites the script that is running
install -d -o root -g root "$BASE/bin"
install -o root -g root -m 755 "$SRC/deploy.sh" "$BASE/bin/deploy.sh"

# the deploy key can do one thing: run the deploy script
install -d -o ahai -g ahai -m 700 "$BASE/.ssh"
echo "command=\"$BASE/bin/deploy.sh\",no-port-forwarding,no-X11-forwarding,no-agent-forwarding,no-pty $PUBKEY" \
  > "$BASE/.ssh/authorized_keys"
chown ahai:ahai "$BASE/.ssh/authorized_keys"; chmod 600 "$BASE/.ssh/authorized_keys"

# ahai may restart its own service, nothing else
echo "ahai ALL=(root) NOPASSWD: /usr/bin/systemctl restart ahai-agent" > /etc/sudoers.d/ahai-agent
chmod 440 /etc/sudoers.d/ahai-agent
visudo -cq

install -m 644 "$SRC/ahai-agent.service" /etc/systemd/system/ahai-agent.service
systemctl daemon-reload
systemctl enable ahai-agent >/dev/null
echo "Fertig. Jetzt $BASE/app/.env ausfüllen und: systemctl restart ahai-agent"
