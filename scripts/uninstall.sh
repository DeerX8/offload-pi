\
#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run as root: sudo bash ./scripts/uninstall.sh"
  exit 1
fi

echo "Stopping service..."
systemctl stop offload.service || true
systemctl disable offload.service || true
rm -f /etc/systemd/system/offload.service
systemctl daemon-reload

echo "NOTE: keeping config and DB:"
echo "  /etc/offload"
echo "  /var/lib/offload"
echo "  /mnt/offload_smb"
echo ""
echo "If you also want to delete them:"
echo "  sudo rm -rf /etc/offload /var/lib/offload /mnt/offload_smb"
