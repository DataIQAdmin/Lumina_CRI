#!/usr/bin/env bash
# One-time setup of the Lumina backend + Lumi AI model on an Oracle Cloud "Always Free" Ubuntu server (Arm).
# Run on the server as the default "ubuntu" user:   bash setup.sh <public-ip>
# It installs: Python 3.12, the backend from the repo's main branch, Ollama with the model, and Caddy for HTTPS.
# Secrets are NOT in this script: you put them in /etc/lumina/backend.env yourself (see backend.env.example).
# Safe to run again: each step skips what is already done.
set -euo pipefail

PUBLIC_IP="${1:?Usage: bash setup.sh <public-ip>}"
HOST="${PUBLIC_IP//./-}.sslip.io"          # free host name for the IP, so Caddy can get an HTTPS certificate
REPO="${REPO:-https://github.com/DataIQAdmin/Lumina_CRI.git}"
BRANCH="${BRANCH:-main}"
MODEL="${MODEL:-qwen2.5:7b}"
APP=/opt/lumina
HERE="$(cd "$(dirname "$0")" && pwd)"   # this folder: setup.sh, backend.env.example, the service file, Caddyfile

echo "== 1/7 System packages"
sudo apt-get update -y
sudo apt-get install -y software-properties-common git curl debian-keyring debian-archive-keyring apt-transport-https
if ! command -v python3.12 >/dev/null; then
  sudo add-apt-repository -y ppa:deadsnakes/ppa
  sudo apt-get update -y
  sudo apt-get install -y python3.12 python3.12-venv python3.12-dev build-essential libpq-dev
fi

echo "== 2/7 Open web ports 80 and 443 in the server's own firewall (Oracle images block them by default)"
for port in 80 443; do
  sudo iptables -C INPUT -p tcp --dport "$port" -j ACCEPT 2>/dev/null \
    || sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport "$port" -j ACCEPT
done
sudo apt-get install -y iptables-persistent
sudo netfilter-persistent save

echo "== 3/7 Ollama and the model (listens on 127.0.0.1 only: never reachable from outside)"
if ! command -v ollama >/dev/null; then
  curl -fsSL https://ollama.com/install.sh | sh
fi
sudo systemctl enable --now ollama
ollama pull "$MODEL"

echo "== 4/7 Backend code ($BRANCH)"
sudo mkdir -p "$APP" && sudo chown "$USER":"$USER" "$APP"
if [ ! -d "$APP/repo/.git" ]; then
  git clone --branch "$BRANCH" "$REPO" "$APP/repo"
else
  git -C "$APP/repo" fetch origin "$BRANCH" && git -C "$APP/repo" checkout "$BRANCH" && git -C "$APP/repo" pull --ff-only
fi
python3.12 -m venv "$APP/venv"
"$APP/venv/bin/pip" install --upgrade pip
"$APP/venv/bin/pip" install -r "$APP/repo/backend/requirements.txt"

echo "== 5/7 Settings file"
sudo mkdir -p /etc/lumina
if [ ! -f /etc/lumina/backend.env ]; then
  sudo cp "$HERE/backend.env.example" /etc/lumina/backend.env
  sudo sed -i "s/__HOST__/$HOST/g" /etc/lumina/backend.env
  sudo chown "$USER":"$USER" /etc/lumina/backend.env
  chmod 600 /etc/lumina/backend.env
  echo "!! Now fill in the secrets:  nano /etc/lumina/backend.env   then run this script again."
  exit 0
fi
if grep -q '=<' /etc/lumina/backend.env; then
  echo "!! /etc/lumina/backend.env still has <...> values. Fill them in, then run this script again."
  exit 1
fi
# Read the settings with python-dotenv, not the shell: database URLs contain & and ? that a shell would misread.
manage() {
  (cd "$APP/repo/backend" && "$APP/venv/bin/python" -c 'import os, subprocess, sys
from dotenv import dotenv_values
os.environ.update({k: v for k, v in dotenv_values("/etc/lumina/backend.env").items() if v})
sys.exit(subprocess.call([sys.executable, "manage.py", *sys.argv[1:]]))' "$@")
}
manage collectstatic --noinput
manage check

echo "== 6/7 Backend service"
sudo cp "$HERE/lumina-backend.service" /etc/systemd/system/lumina-backend.service
sudo sed -i "s/__USER__/$USER/g" /etc/systemd/system/lumina-backend.service
sudo systemctl daemon-reload
sudo systemctl enable --now lumina-backend
sudo systemctl restart lumina-backend

echo "== 7/7 Caddy (HTTPS for https://$HOST)"
if ! command -v caddy >/dev/null; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
  sudo apt-get update -y && sudo apt-get install -y caddy
fi
sed "s/__HOST__/$HOST/g" "$HERE/Caddyfile" | sudo tee /etc/caddy/Caddyfile >/dev/null
sudo systemctl reload caddy || sudo systemctl restart caddy

echo
echo "Done. Backend: https://$HOST/api/health/"
echo "Next: point frontend/vercel.json at https://$HOST (see deploy/oracle/README.md, step 7)."
