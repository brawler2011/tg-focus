#!/bin/sh
# Install tg-focus for the current user (no root needed).
set -eu

SRC=$(cd "$(dirname "$0")" && pwd)
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"
APP_DIR="$DATA/tg-focus"
BIN="$HOME/.local/bin/tg-focus"
APPS="$DATA/applications"
UNIT_DIR="$CONFIG/systemd/user"

die() { echo "tg-focus: $*" >&2; exit 1; }

PYTHON=$(command -v python3) || die "python3 не найден"
if ! "$PYTHON" -c 'import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk' 2>/dev/null; then
    cat >&2 <<'EOF'
tg-focus: нужен PyGObject с GTK3. Установи:
  Arch:          sudo pacman -S python-gobject gtk3
  Debian/Ubuntu: sudo apt install python3-gi gir1.2-gtk-3.0
  Fedora:        sudo dnf install python3-gobject gtk3
EOF
    exit 1
fi
command -v notify-send >/dev/null || echo "tg-focus: notify-send не найден (пакет libnotify / libnotify-bin) — уведомлений не будет" >&2
[ -n "${TG_FOCUS_NO_SYSTEMD:-}" ] || command -v systemctl >/dev/null || die "нужен systemd (systemctl --user)"

mkdir -p "$APP_DIR" "$(dirname "$BIN")" "$APPS" "$UNIT_DIR"
install -m 0755 "$SRC/tg_focus.py" "$APP_DIR/tg_focus.py"

cat > "$BIN" <<EOF
#!/bin/sh
exec "$PYTHON" "$APP_DIR/tg_focus.py" "\$@"
EOF
chmod 0755 "$BIN"

cat > "$UNIT_DIR/tg-focus.service" <<EOF
[Unit]
Description=Telegram focus barrier

[Service]
Type=simple
ExecStart=$PYTHON $APP_DIR/tg_focus.py daemon
Restart=on-failure
RestartSec=1
UMask=0077

[Install]
WantedBy=default.target
EOF

cat > "$APPS/tg-focus.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Фокус на 8 часов
Name[en]=Focus for 8 hours
Comment=Блокировка Telegram с паузой и уравнением для выхода
Exec=$BIN start
Icon=preferences-system-time
Terminal=false
Categories=Utility;
Keywords=focus;telegram;фокус;блокировка;
StartupNotify=false
EOF

# Override Telegram's launcher so menu entries and tg:// links go through tg-focus.
# Copy the system .desktop file (whatever the distro calls it) and rewrite its main Exec.
find_system_desktop() {
    dirs="${XDG_DATA_DIRS:-/usr/local/share:/usr/share}:/var/lib/flatpak/exports/share:$DATA/flatpak/exports/share"
    old_ifs=$IFS; IFS=:
    for d in $dirs; do
        if [ -f "$d/applications/$1" ]; then IFS=$old_ifs; echo "$d/applications/$1"; return 0; fi
    done
    IFS=$old_ifs; return 1
}
overridden=""
for name in org.telegram.desktop.desktop telegram-desktop.desktop telegramdesktop.desktop telegram-desktop_telegram-desktop.desktop; do
    target="$APPS/$name"
    # never treat our own override as the system file
    if [ -f "$target" ] && grep -q 'tg-focus launch-telegram' "$target"; then rm -f "$target"; fi
    system=$(find_system_desktop "$name") || continue
    awk -v exec="Exec=$BIN launch-telegram -- %U" '
        /^\[/ { main = ($0 == "[Desktop Entry]") }
        main && /^Exec=/ { print exec; next }
        main && /^(TryExec|DBusActivatable)=/ { next }
        { print }
        $0 == "[Desktop Entry]" { print "DBusActivatable=false" }
    ' "$system" > "$target"
    overridden="$overridden $name"
done
if [ -z "$overridden" ]; then
    cat > "$APPS/org.telegram.desktop.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Telegram
Exec=$BIN launch-telegram -- %U
Icon=org.telegram.desktop
Terminal=false
StartupWMClass=TelegramDesktop
Categories=Chat;Network;InstantMessaging;
MimeType=x-scheme-handler/tg;
DBusActivatable=false
EOF
    overridden=" org.telegram.desktop.desktop"
fi
if command -v update-desktop-database >/dev/null; then update-desktop-database "$APPS" 2>/dev/null || true; fi

if [ -z "${TG_FOCUS_NO_SYSTEMD:-}" ]; then
    systemctl --user daemon-reload
    systemctl --user reenable tg-focus.service
    systemctl --user restart tg-focus.service
fi

echo "tg-focus установлен."
echo "  команда:    $BIN start|status|unlock|launch-telegram"
echo "  ярлыки:     tg-focus.desktop,$overridden"
echo "  служба:     systemctl --user status tg-focus.service"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "  внимание: ~/.local/bin не в PATH" ;; esac
echo "Горячие клавиши настрой сам (примеры в README.md)."
