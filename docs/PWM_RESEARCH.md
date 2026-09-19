# PWM Research - Acer Nitro ANV15-52

Target machine:

- Vendor: Acer
- Product: Nitro ANV15-52
- Board: Sportage_RTH
- BIOS: V1.53
- Kernel observed: 7.1.5+kali-amd64

## Current state

`acer_wmi predator_v4=1` exposes:

- `/sys/firmware/acpi/platform_profile`
- `/sys/firmware/acpi/platform_profile_choices`
- Acer hwmon temps and fan RPMs

It does not expose `pwm1` / `pwm2` on this DMI today.

## What the matching kernel source shows

In Kali `linux-source-7.1` for 7.1.5-1kali1:

- `ACER_CAP_PLATFORM_PROFILE = BIT(10)`
- `ACER_CAP_HWMON = BIT(11)`
- `ACER_CAP_PWM = BIT(12)`
- PWM is exposed only when `has_cap(ACER_CAP_PWM)`.
- The hwmon PWM writer does not use raw EC offsets. It calls Acer WMI methods:
  `WMID_gaming_set_fan_behavior()` and `WMID_gaming_set_gaming_fan_speed()`.
- Existing PWM-enabled quirks include `Nitro AN515-58`, `Predator PH16-72`,
  `Predator PHN16-72`, and `Predator PT14-51`.

So the clean path is to enable the existing Acer WMI PWM path for ANV15-52
instead of inventing a direct EC writer.

## Why not raw EC writes first

Community reverse engineering for older Nitro models shows EC offsets such as:

- CPU manual mode: `0x22`
- GPU manual mode: `0x21`
- CPU speed: `0x37`
- GPU speed: `0x3a`

But this ANV15-52 already has a different observed EC map:

- GPU temperature tracks at `0x59`
- CPU fan RPM is at `0x5c:0x5d`
- GPU fan RPM is at `0x6a:0x6b`
- thermal profile nibble is at `0x54`
- `0xf5` was observed as a manual-PWM-looking byte but stayed `0` in auto

That mismatch means the older EC register map is not safe to write blindly.
The running kernel also already contains the WMI fan-control code, so a DMI
quirk or force-caps probe is the better engineering route.

## Artifacts added

- `kernel/acer-wmi-anv15-52-pwm.patch`
  Adds an ANV15-52 / Sportage_RTH quirk with `.predator_v4 = 1` and `.pwm = 1`.

- `tools/probe_acer_wmi_pwm_force_caps.sh`
  Manual root-only probe that reloads `acer_wmi` with
  `predator_v4=1 force_caps=0x1c00`.

- `tools/build_patched_acer_wmi.sh`
  Builds a patched `acer-wmi.ko` into `build/acer-wmi-anv15-52/` without
  installing it.

## Test sequence

1. Try the force-caps probe first:

   ```bash
   sudo ./tools/probe_acer_wmi_pwm_force_caps.sh
   ```

2. If `pwm1` / `pwm2` appear under Acer hwmon, test gently:

   ```bash
   HWMON=/sys/class/hwmon/$(grep -l '^acer$' /sys/class/hwmon/*/name | cut -d/ -f5)
   echo 1 | sudo tee "$HWMON/pwm1_enable"
   echo 1 | sudo tee "$HWMON/pwm2_enable"
   echo 128 | sudo tee "$HWMON/pwm1"
   echo 128 | sudo tee "$HWMON/pwm2"
   cat "$HWMON/fan1_input" "$HWMON/fan2_input"
   ```

3. Restore automatic firmware behavior:

   ```bash
   echo 2 | sudo tee "$HWMON/pwm1_enable"
   echo 2 | sudo tee "$HWMON/pwm2_enable"
   ```

4. If force-caps works, build the proper patched module:

   ```bash
   ./tools/build_patched_acer_wmi.sh
   ```

Do not install the patched module until the force-caps probe proves that the
firmware accepts the WMI fan-speed path.
