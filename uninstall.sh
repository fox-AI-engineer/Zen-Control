#!/usr/bin/env bash
# uninstall.sh - Phase-2 rollback: stops+disables zenhd.service, removes the four
# installed files, restores the newest /var/backups/zencontrol snapshot if present.
# Safe to re-run. Requires root.
set -euo pipefail
ZEN=/usr/local/bin
ETC=/etc/zencontrol
MOD=/etc/modprobe.d
UNIT=/lib/systemd/system
BAK=/var/backups/zencontrol
if systemctl is-active --quiet zenhd.service 2>/dev/null; then
  systemctl stop zenhd.service
  echo "stopped zenhd.service (daemon auto-restored balanced on exit)"
fi
if systemctl is-enabled --quiet zenhd.service 2>/dev/null; then
  systemctl disable zenhd.service
fi
systemctl daemon-reload
rm -f "$ZEN/zenhd.py" "$ZEN/zenctl.py" "$ETC/zen_curves.yaml" "$UNIT/zenhd.service" "$MOD/zencontrol-acer-wmi.conf"
TARGET_USER=${SUDO_USER:-$(stat -c '%U' /home/zentrix 2>/dev/null || true)}
if [ -n "$TARGET_USER" ] && getent passwd "$TARGET_USER" >/dev/null 2>&1; then
  TARGET_HOME=$(getent passwd "$TARGET_USER" | cut -d: -f6)
  rm -f "$TARGET_HOME/.config/autostart/zenctl.desktop"
fi
LATEST=$(ls -1d "$BAK"/* 2>/dev/null | sort | tail -1 || true)
if [ -n "$LATEST" ] && [ -d "$LATEST" ]; then
  for f in "$LATEST/usr/local/bin/zenhd.py" "$LATEST/usr/local/bin/zenctl.py" \
           "$LATEST/etc/zencontrol/zen_curves.yaml" "$LATEST/lib/systemd/system/zenhd.service"; do
    if [ -e "$f" ]; then
      mkdir -p "$(dirname "${f#"$LATEST"/}")"
      cp -a "$f" "${f#"$LATEST"/}"
    fi
  done
  systemctl daemon-reload
  echo "restored previous files from $LATEST"
fi
echo "uninstall/rollback complete"
