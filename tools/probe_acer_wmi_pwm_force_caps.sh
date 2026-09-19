#!/usr/bin/env bash
# Probe Acer WMI PWM exposure without patching the module on disk.
# This unloads/reloads acer_wmi with force_caps=0x1c00, which enables:
#   BIT(10) platform_profile + BIT(11) hwmon + BIT(12) pwm
# It is intentionally a manual script, not called by install.sh.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "run as root"
  exit 1
fi

if ! lsmod | grep -q '^acer_wmi'; then
  echo "acer_wmi is not currently loaded; continuing"
fi

echo "Current Acer hwmon:"
for h in /sys/class/hwmon/hwmon*; do
  [ -r "$h/name" ] || continue
  if [ "$(cat "$h/name")" = "acer" ]; then
    echo "  $h"
    ls "$h" | grep -E '^(fan|pwm|temp)[0-9]' || true
  fi
done

echo
echo "Reloading acer_wmi with predator_v4=1 force_caps=0x1c00..."
modprobe -r acer_wmi
modprobe acer_wmi predator_v4=1 force_caps=0x1c00

echo
echo "After reload:"
found_pwm=0
for h in /sys/class/hwmon/hwmon*; do
  [ -r "$h/name" ] || continue
  if [ "$(cat "$h/name")" = "acer" ]; then
    echo "  $h"
    ls "$h" | grep -E '^(fan|pwm|temp)[0-9]' || true
    if [ -e "$h/pwm1" ] || [ -e "$h/pwm2" ]; then
      found_pwm=1
    fi
  fi
done

if [ "$found_pwm" -eq 1 ]; then
  echo
  echo "PWM is exposed. Manual fan control should use:"
  echo "  pwm*_enable: 0=turbo, 1=manual/custom, 2=auto"
  echo "  pwm*:        0..255 duty"
else
  echo
  echo "PWM still not exposed. The DMI quirk patch/module rebuild is required,"
  echo "or this BIOS rejects the WMI fan-speed path for ANV15-52."
fi
