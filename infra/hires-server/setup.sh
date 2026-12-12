#!/usr/bin/env bash
# Run on the server, once, from the cloned repo. Installs everything the builds and the Mapbox upload
# need, asks for your Mapbox token and your Google sign-in, and runs the tests to prove the install.
# Safe to re-run: finished steps are skipped. Guide: docs/cloud-server.md
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DATA="${PF_DOWNSCALED_DATA:-$HOME/work/pf-downscaled-data}"
NODE_MAJOR=24
PYTHON=3.13

export PATH="$HOME/.local/bin:$PATH:/snap/bin" # where uv and the snap-installed CLIs land

step() { printf '\n== %s\n' "$*"; }

step "system packages"
sudo apt-get update -q
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q build-essential curl git htop tmux unzip

step "Google Cloud and AWS command lines"
command -v gcloud >/dev/null || sudo snap install google-cloud-cli --classic
command -v aws >/dev/null || sudo snap install aws-cli --classic

step "Node $NODE_MAJOR"
if [[ $(node --version 2>/dev/null) != "v$NODE_MAJOR".* ]]; then
  curl -fsSL "https://deb.nodesource.com/setup_$NODE_MAJOR.x" | sudo -E bash -
  sudo apt-get install -y -q nodejs
fi

step "uv (installs Python $PYTHON for hires-maps)"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh

step "hires-maps"
cd "$REPO/hires-maps"
uv venv --allow-existing --python "$PYTHON" .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/pytest -q

step "vector-tiles"
cd "$REPO/vector-tiles"
npm ci --no-audit --no-fund
touch .env
chmod 600 .env
if ! grep -q '^MAPBOX_ACCESS_TOKEN=.' .env; then
  echo "Paste the Mapbox token: MAPBOX_ACCESS_TOKEN in vector-tiles/.env on your laptop."
  read -r -s -p "Token (hidden as you paste): " token
  echo
  [[ -n $token ]] || { echo "no token given; re-run this script to add it" >&2; exit 1; }
  grep -v '^MAPBOX_ACCESS_TOKEN=' .env >.env.new || true
  printf 'MAPBOX_ACCESS_TOKEN=%s\n' "$token" >>.env.new
  mv .env.new .env
  chmod 600 .env
fi
# APP_ENV=local makes the uploader read the built files from this disk rather than from S3.
grep -q '^APP_ENV=' .env || echo 'APP_ENV=local' >>.env
grep -qx 'APP_ENV=local' .env || echo "warning: vector-tiles/.env sets APP_ENV to something other than local" >&2

step "Google sign-in (for the downscaled data bucket)"
if [[ -z $(gcloud auth list --filter=status:ACTIVE --format='value(account)' 2>/dev/null) ]]; then
  echo "Open the link below on your laptop, sign in with the Google account that can read the bucket,"
  echo "and paste the code it gives you back here."
  gcloud auth login --no-launch-browser
fi
gcloud auth list --filter=status:ACTIVE --format='value(account)'

step "shell and tmux"
mkdir -p "$DATA"
# Every new shell gets the `hires-maps` command.
activate="source $REPO/hires-maps/.venv/bin/activate"
grep -qsxF "$activate" ~/.bashrc || echo "$activate" >>~/.bashrc
# Scroll with the mouse wheel, and keep plenty of build output to scroll back through.
[[ -f ~/.tmux.conf ]] || printf 'set -g mouse on\nset -g history-limit 100000\n' >~/.tmux.conf
tmux source-file ~/.tmux.conf 2>/dev/null || true

step "done"
echo "Next: $REPO/infra/hires-server/download-data.sh"
echo "Open a new tmux window (Ctrl-b c) so the hires-maps command is on your PATH."
