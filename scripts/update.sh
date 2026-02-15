\
#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run as root: sudo bash ./scripts/update.sh"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(realpath "${SCRIPT_DIR}/..")"

cd "${APP_DIR}"

echo "[1/3] Updating Python dependencies..."
. .venv/bin/activate
pip install -r requirements.txt

echo "[2/3] Restarting service..."
systemctl restart offload.service

echo "[3/3] Done."
