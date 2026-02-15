\
#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run as root: sudo bash ./scripts/install.sh"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(realpath "${SCRIPT_DIR}/..")"

echo "[1/8] Installing apt dependencies..."
apt-get update
apt-get install -y python3-venv python3-pip git cifs-utils avahi-daemon curl

echo "[2/8] Enabling Avahi (offload.local mDNS)..."
systemctl enable --now avahi-daemon || true

echo "[3/8] (Optional) Installing Tailscale if missing..."
if ! command -v tailscale >/dev/null 2>&1; then
  echo "  tailscale not found, attempting install via official script..."
  if curl -fsSL https://tailscale.com/install.sh | sh; then
    echo "  tailscale installed."
  else
    echo "  WARNING: tailscale install failed. You can install it manually later."
  fi
else
  echo "  tailscale already installed."
fi

echo "[4/8] Creating virtualenv + installing Python requirements..."
cd "${APP_DIR}"
python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

echo "[5/8] Creating config + state directories..."
mkdir -p /etc/offload
mkdir -p /var/lib/offload
mkdir -p /mnt/offload_smb

# Create default config if not exists (kept outside repo for safe updates)
if [[ ! -f /etc/offload/config.yaml ]]; then
  echo "  Creating default /etc/offload/config.yaml"
  python -c "from offload_app.config import load_config; load_config('/etc/offload/config.yaml')"
else
  echo "  Existing config found: /etc/offload/config.yaml (keeping)"
fi

echo "[6/8] Installing systemd service..."
SERVICE_SRC="${APP_DIR}/systemd/offload.service"
SERVICE_DST="/etc/systemd/system/offload.service"
sed "s|__APP_DIR__|${APP_DIR}|g" "${SERVICE_SRC}" > "${SERVICE_DST}"

systemctl daemon-reload
systemctl enable offload.service

echo "[7/8] Starting service..."
systemctl restart offload.service

echo "[8/8] Done."
echo ""
echo "Open UI:"
echo "  http://offload.local:8080  (if Avahi hostname is 'offload')"
echo "  or http://<PI_IP>:8080"
echo ""
echo "Tailscale:"
echo "  sudo tailscale up"
