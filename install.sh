#!/usr/bin/env bash
# install.sh - Zen Control Phase-2 installer (aspiring NitroSense replica).
# Non-destructive, atomic-ish, with rollback. Copy: /usr/local/bin/zendhd.py
# (daemon), /usr/local/bin/zenctl.py (tray), /etc/zencontrol/zen_curves.yaml
# (cooling curves), /lib/systemd/system/zenhd.service, /etc/zencontrol/state.json
# seed. Leaves the OLD files intact as *.bak for rollback. Run as root.
set -euo pipefail
R=/usr/local/bin
C=/etc/zencontrol
U=/lib/systemd/system
SRC=$(cd "$(dirname "$0")" && pwd)
ts=$(date +%Y%m%d%H%M%S)
BACK=/var/backups/zencontrol/$ts
mkdir -p "$BACK" "$C" "$U" 2>/dev/null
# Back up anything that already exists at destination (rollback source).
for f in "$R/zenhd.py" "$R/zenctl.py" "$C/zen_curves.yaml" "$U/zenhd.service"; do
  if [ -e "$f" ]; then
    mkdir -p "$(dirname "$BACK$f")"
    cp -a "$f" "$BACK$f"
  fi
done
# Copy new files (keep .bak alongside for instantaneous manual rollback).
cp -a "$SRC/usr_local_bin/zenhd.py" "$R/zenhd.py"
cp -a "$SRC/usr_local_bin/zenctl.py" "$R/zenctl.py"
cp -a "$SRC/etc/zen_curves.yaml"  "$C/zen_curves.yaml"
cp -a "$SRC/etc/systemd/system/zenhd.service" "$U/zenhd.service"
[ -e "$R/zenhd.py.bak" ] || cp -a "$R/zenhd.py" "$R/zenhd.py.bak"
chmod 755 "$R/zenhd.py" "$R/zenctl.py"
if ! getent group zencontrol >/dev/null; then
  groupadd --system zencontrol
fi
TARGET_USER=${SUDO_USER:-$(stat -c '%U' "$SRC")}
if [ -n "$TARGET_USER" ] && id "$TARGET_USER" >/dev/null 2>&1; then
  usermod -aG zencontrol "$TARGET_USER"
fi
# Seed first-run state (balanced) but don't clobber an existing tunable state.
if [ ! -e "$C/state.json" ]; then
  printf '{"profile": "balanced", "version": "0.1.0"}\n' > "$C/state.json"
fi
systemctl daemon-reload
systemctl enable --now zenhd.service
if [ -n "$TARGET_USER" ] && id "$TARGET_USER" >/dev/null 2>&1; then
  TARGET_HOME=$(getent passwd "$TARGET_USER" | cut -d: -f6)
  install -d -m 700 -o "$TARGET_USER" -g "$(id -gn "$TARGET_USER")" "$TARGET_HOME/.config/autostart"
  # Tray runs from its own venv inside the repo, owned by the desktop user.
  VENV="$SRC/.venv"
  [ -x "$VENV/bin/python" ] || sudo -u "$TARGET_USER" python3 -m venv "$VENV"
  sudo -u "$TARGET_USER" "$VENV/bin/python" -c 'import PySide6' 2>/dev/null \
    || sudo -u "$TARGET_USER" "$VENV/bin/pip" install PySide6
  DESK="$TARGET_HOME/.config/autostart/zenctl.desktop"
  sed "s|^Exec=.*|Exec=$VENV/bin/python $R/zenctl.py|" "$SRC/etc/zencontrol/zenctl.desktop" > "$DESK"
  chown "$TARGET_USER:$(id -gn "$TARGET_USER")" "$DESK"
  chmod 644 "$DESK"
fi
echo "installed. rollback: $BACK   (see uninstall.sh / README)".
