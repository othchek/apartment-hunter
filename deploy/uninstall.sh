#!/usr/bin/env bash
# Stop and remove the Apartment Hunter systemd user service (data/ and browser-profile/ are kept).
set -euo pipefail

unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
unit="apartment-hunter.service"

systemctl --user disable --now "$unit" 2>/dev/null || true
rm -f "$unit_dir/$unit"
systemctl --user daemon-reload
systemctl --user reset-failed "$unit" 2>/dev/null || true
echo "Apartment Hunter service removed (your data and Facebook profile were not touched)."
