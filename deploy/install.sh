#!/usr/bin/env bash
# Install/refresh the Apartment Hunter systemd user service. Safe to run again.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
unit="apartment-hunter.service"

mkdir -p "$unit_dir"
install -m 0644 "$here/$unit" "$unit_dir/$unit"
systemctl --user daemon-reload
systemctl --user enable "$unit"
# restart (not just start) so a changed unit or code takes effect on re-install
systemctl --user restart "$unit"

sleep 3
systemctl --user --no-pager status "$unit" | head -n 12 || true

workdir="$(sed -n 's/^WorkingDirectory=//p' "$here/$unit")"
if [ ! -d "$workdir/browser-profile" ]; then
  echo
  echo "Note: no Facebook profile yet - Facebook scrapes are skipped until you run:"
  echo "  cd $workdir && uv run hunter login-facebook"
fi
echo
echo "Apartment Hunter: http://127.0.0.1:8765"
echo "Logs:   journalctl --user -u apartment-hunter -f"
echo "Status: cd $workdir && uv run hunter status"
