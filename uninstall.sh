#!/bin/sh
# Remove tg-focus for the current user. Keybindings you added must be removed by hand.
set -u
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}"

systemctl --user disable --now tg-focus.service 2>/dev/null
rm -f "$CONFIG/systemd/user/tg-focus.service" "$HOME/.local/bin/tg-focus" "$DATA/applications/tg-focus.desktop"
for f in "$DATA"/applications/*.desktop; do
    if [ -f "$f" ] && grep -q 'tg-focus launch-telegram' "$f"; then rm -f "$f"; fi
done
rm -rf "$DATA/tg-focus" "$STATE/tg-focus"
systemctl --user daemon-reload 2>/dev/null
if command -v update-desktop-database >/dev/null; then update-desktop-database "$DATA/applications" 2>/dev/null; fi
echo "tg-focus удалён."
