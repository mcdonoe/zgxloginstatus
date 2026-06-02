#!/usr/bin/env bash
# install.sh — Install zgx-status system-wide so it runs on login for all users
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="/usr/local/bin/zgx-status"
PROFILE="/etc/profile.d/zgx-status.sh"

echo "[1/3] Installing $DEST"
sudo install -m 755 "$SCRIPT_DIR/zgx-status.py" "$DEST"

echo "[2/3] Installing login hook → $PROFILE"
sudo tee "$PROFILE" > /dev/null << 'EOF'
# Run ZGX status overview on interactive login shells
if [[ $- == *i* ]] && [[ -z "${ZGX_STATUS_SHOWN:-}" ]]; then
    export ZGX_STATUS_SHOWN=1
    /usr/local/bin/zgx-status 2>/dev/null || true
fi
EOF

echo "[3/3] Done."
echo ""
echo "  zgx-status is now installed."
echo "  It will run automatically on every interactive login."
echo "  You can also run it manually at any time: zgx-status"
echo ""
echo "  To uninstall:"
echo "    sudo rm $DEST $PROFILE"
