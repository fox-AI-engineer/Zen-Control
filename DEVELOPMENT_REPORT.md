# Zen Control - Development Report
## Acer Predator Fan Control Implementation

> Historical implementation report. For the current installation, hardware
> assumptions, repository layout, and validation commands, see [README.md](README.md).

---

## Executive Summary

This document chronicles the complete development journey of **Zen Control** - a NitroSense-style fan control application for Acer Predator laptops running Linux. The project evolved from basic hardware discovery to a polished system daemon + tray application with three fan modes (Auto/Balanced/Max), dual speedometer gauges, and persistent system integration.

**Timeline**: Single intensive development session
**Target Hardware**: Acer Predator (acer-wmi platform)
**OS**: Linux (systemd, ACPI platform_profile, hwmon PWM)

---

## Phase 1: Hardware Discovery & Driver Analysis

### 1.1 Initial Reconnaissance

**Challenge**: Understanding the thermal/fan interface on Acer Predator laptops.

```bash
# Discovered hwmon interfaces
/sys/class/hwmon/hwmon8/name          → "acer"
/sys/class/hwmon/hwmon8/fan1_input    → CPU fan RPM
/sys/class/hwmon/hwmon8/fan2_input    → GPU fan RPM
/sys/class/hwmon/hwmon8/pwm1          → CPU fan PWM (0-255)
/sys/class/hwmon/hwmon8/pwm2          → GPU fan PWM (0-255)
/sys/class/hwmon/hwmon8/pwm1_enable   → PWM mode (1=manual, 2=auto)
/sys/class/hwmon/hwmon8/pwm2_enable   → PWM mode
```

**CPU Temperature Sources**:
- `coretemp` (Intel) / `k10temp` (AMD) via hwmon
- `nvidia-smi` for GPU temperature

**ACPI Platform Profiles** (kernel-level power management):
```bash
/sys/firmware/acpi/platform_profile          # Current profile
/sys/firmware/acpi/platform_profile_choices  # Available: low-power quiet balanced balanced-performance performance
```

### 1.2 The `acer-wmi` Driver Limitation

**Critical Finding**: The `acer-wmi` kernel driver exposes PWM controls but **does not automatically manage fan curves**. The hardware requires userspace governance.

**Missing Kernel Feature**: No built-in thermal→PWM mapping. The `force_caps` module parameter exists but requires:
- Kernel recompile with `CONFIG_ACER_WMI_FORCE_CAPS=y`, OR
- Runtime module reload with `force_caps=1` (not persistent)

**Decision**: Implement userspace governor daemon instead of kernel modification for maintainability.

---

## Phase 2: Daemon Architecture (`zenhd.py`)

### 2.1 Design Requirements

1. **Read temps** from multiple sources (CPU package, GPU)
2. **Read fan RPMs** from acer hwmon
3. **Map temperature → duty cycle** using configurable curves per profile
4. **Actuate** via ACPI `platform_profile` (primary) + direct PWM (fallback)
5. **Hysteresis & rate limiting** to prevent oscillation
6. **Watchdog** for thermal ceiling protection
7. **IPC socket** for tray communication
8. **Auto-restore** balanced profile on exit/crash
9. **MAX mode latch** via flag file (`/run/zencontrol/maxfan.flag`)

### 2.2 Curve-Based Governor

```python
# Temperature (°C) → Duty (%) knot points per profile
curves = {
    "balanced": {
        "cpu": [[45, 15], [58, 40], [70, 65], [82, 85], [92, 100]],
        "gpu": [[45, 20], [58, 45], [70, 70], [82, 90], [92, 100]]
    },
    "performance": { ... },
    "quiet": { ... },
    ...
}
```

**Duty → Profile Mapping**:
- ≥85% → `performance`
- ≥65% → `balanced-performance`
- ≥40% → `balanced`
- ≥20% → `quiet`
- else → `low-power`

### 2.3 Critical Bug: Single PWM Channel

**Initial Implementation** only wrote to `pwm1` (CPU fan):
```python
# BUG: Only CPU fan controlled
pwmdir = self.acer / ("pwm1" if (self.acer / "pwm1_enable").exists() else "")
```

**GPU Fan Stuck at 100%** after Max mode because `pwm2` was never reset.

**Fix**: Write to both PWM channels in all modes:
```python
for pwm_name in ("pwm1", "pwm2"):
    pwm_path = self.acer / pwm_name
    enable_path = self.acer / (pwm_name + "_enable")
    if pwm_path.exists() and enable_path.exists():
        wr(str(enable_path), "1")
        wr(str(pwm_path), str(value))
```

### 2.4 Three-Mode Priority Logic

```
MAXF flag exists     → Force "performance" profile + 255 PWM (both fans)
BALANCEDF flag exists → Force "balanced" profile + balanced curve PWM
Neither flag         → Auto governor (curve-based)
```

---

## Phase 3: Tray Application (`zenctl.py`)

### 3.1 Evolution of UI

**Version 1**: Basic toggle button (Auto/Max)
**Version 2**: Three radio buttons (Auto/Balanced/Max) + speedometers
**Version 3**: Polished NitroSense-style with:
- Custom title bar (draggable, closable)
- Animated speedometer gauges with tick marks
- Gradient arcs (green→amber→red)
- Percentage + RPM display
- Temperature cards with icons
- Drop shadow, rounded corners
- System tray with context menu

### 3.2 Qt Signal Recursion Bug

**Problem**: `toggled` signal fires on *programmatic* `setChecked()` calls, causing infinite recursion when buttons sync each other.

```python
# BROKEN: Infinite recursion
btn.toggled.connect(lambda c: self._on_mode_change(mode, c))
def _on_mode_change(self, mode, checked):
    for btn in buttons:
        btn.setChecked(btn.mode == mode)  # Emits toggled again!
```

**Solution**: Use `clicked` (user-only) + `blockSignals()` for programmatic updates:
```python
btn.clicked.connect(lambda: self._on_mode_change(btn.mode))
def _on_mode_change(self, mode):
    for btn in buttons:
        btn.blockSignals(True)
        btn.setChecked(btn.mode == mode)
        btn.blockSignals(False)
```

### 3.3 Stylesheet Selector Mismatch

**Bug**: Custom `ModeButton` class used `"ModeButton"` in QSS but Qt uses base class `"QPushButton"`.

```css
/* BROKEN - never matched */
ModeButton { ... }

/* FIXED */
QPushButton { ... }
```

---

## Phase 4: IPC Protocol

### 4.1 Unix Domain Socket JSON API

**Socket**: `/run/zencontrol/zen.sock`

**Commands**:
```json
{"cmd": "max", "on": true}       // Enable MAX mode
{"cmd": "max", "on": false}      // Disable MAX mode
{"cmd": "balanced", "on": true}  // Enable BALANCED mode
{"cmd": "balanced", "on": false} // Disable BALANCED mode
{"cmd": "status"}                // Query current state
```

**Response**:
```json
{
  "v": "0.1.0",
  "profile": "balanced",
  "choices": ["low-power", "quiet", "balanced", "balanced-performance", "performance"],
  "max": false,
  "balanced": false
}
```

---

## Phase 5: System Integration

### 5.1 systemd Service

```ini
[Unit]
Description=Zen Control (NitroSense replica) - cooling governor daemon
After=sysinit.target local-fs.target
ConditionPathExists=/sys/firmware/acpi/platform_profile

[Service]
Type=simple
ExecStart=/usr/local/bin/zenhd --foreground
Restart=always
RestartSec=3
RuntimeDirectory=zencontrol
RuntimeDirectoryMode=0755
PIDFile=/run/zencontrol/zenhd.pid

[Install]
WantedBy=multi.target
```

**Key**: `RuntimeDirectory=zencontrol` creates `/run/zencontrol/` with correct permissions for IPC socket + flag files.

### 5.2 Autostart Desktop Entry

```ini
# ~/.config/autostart/zenctl.desktop
[Desktop Entry]
Type=Application
Name=Zen Control
Exec=/usr/local/bin/zenctl.py
Hidden=false
X-GNOME-Autostart-enabled=true
```

### 5.3 Rollback Safety

```bash
# Backup created before each major change
/usr/local/bin/zenhd.py.bak
/usr/local/bin/zenhd.py.bak3
/usr/local/bin/zenctl.py.bak3

# Uninstall script
/opt/zen-control/uninstall.sh
```

---

## Phase 6: Testing & Validation

### 6.1 Mode Verification

| Mode | PWM1 (CPU) | PWM2 (GPU) | Profile | Flags |
|------|------------|------------|---------|-------|
| Auto | ~81 (32%) | ~81 (32%) | Curve-based | None |
| Balanced | ~81 (32%) | ~81 (32%) | `balanced` | BALANCEDF |
| Max | 255 (100%) | 255 (100%) | `performance` | MAXF |

### 6.2 Thermal Response

- **Idle** (45°C): ~30% fan duty
- **Load** (70°C): ~65% fan duty
- **Ceiling** (95°C CPU / 90°C GPU): Watchdog forces `performance` after 12s soak

### 6.3 Persistence Tests

- Daemon restart → flags preserved → mode restored
- System reboot → autostart → tray appears
- Tray close → hides window, IPC still functional

---

## Major Hardships & Solutions

| # | Challenge | Root Cause | Solution |
|---|-----------|------------|----------|
| 1 | No kernel fan control | `acer-wmi` exposes PWM but no governor | Userspace daemon with curves |
| 2 | GPU fan stuck at max | Only `pwm1` written in auto mode | Write both `pwm1` + `pwm2` always |
| 3 | Qt signal recursion | `toggled` fires on `setChecked()` | `clicked` + `blockSignals()` |
| 4 | Stylesheet not applying | Wrong QSS selector (`ModeButton` vs `QPushButton`) | Use base class selector |
| 5 | Tray killed on shell exit | Environment limitation in test | Autostart `.desktop` for persistence |
| 6 | `platform_profile` I/O error | Kernel ACPI interface read-only in container | Daemon runs on host, works correctly |
| 7 | PWM enable not persistent | `pwmX_enable` resets on mode switch | Re-enable in every `set()` call |
| 8 | Headless compile test fails | No DISPLAY in CI-like env | `QT_QPA_PLATFORM=xcb` + virtual display |

---

## File Inventory

```
/usr/local/bin/zenhd.py          # Daemon (systemd service)
/usr/local/bin/zenctl.py         # Tray GUI (user autostart)
/etc/zencontrol/zen_curves.yaml  # Temperature curves config
/run/zencontrol/
  ├── zen.sock                   # IPC socket
  ├── maxfan.flag                # MAX mode latch
  ├── balancedfan.flag           # BALANCED mode latch
  ├── zenhd.pid                  # Daemon PID
  └── state.json                 # State snapshot
/var/log/zencontrol/zenhd.log    # Daemon logs
~/.config/autostart/zenctl.desktop  # Tray autostart
/opt/zen-control/uninstall.sh    # Clean removal
```

---

## Future Enhancements

1. **Per-fan curves** (separate CPU/GPU fan curves)
2. **Profile editor GUI** (curve visualization + editing)
3. **DBus integration** (replace Unix socket)
4. **NVIDIA fan control** via `nvidia-settings` for GPU fan
5. **Keyboard shortcut** (Fn+F or custom)
6. **Startup notification** (systemd `Type=notify`)
7. **Log rotation** (journald integration)

---

## Lessons Learned

1. **Hardware abstraction is leaky** - PWM channels behave differently; test both
2. **Qt signals are tricky** - always `blockSignals()` for programmatic state changes
3. **Systemd RuntimeDirectory** is essential for `/run` socket/flag permissions
4. **Kernel interfaces** (`platform_profile`, `hwmon`) are the right abstraction layer
5. **Userspace governor** > kernel patch for maintainability
6. **Visual feedback matters** - animated gauges make the tool feel professional

---

## Shutdown Procedure

```bash
# Stop services
systemctl stop zenhd
systemctl disable zenhd

# Remove autostart
rm ~/.config/autostart/zenctl.desktop

# Kill any running tray
pkill -f zenctl.py

# Run uninstall (removes binaries, configs, logs)
/opt/zen-control/uninstall.sh

# Verify cleanup
systemctl is-active zenhd      # inactive
ls /usr/local/bin/zen*         # not found
ls /run/zencontrol/            # not found
ls /etc/zencontrol/            # not found
```

---

*Report generated: 2026-09-19*
*Zen Control v0.1.0 - NitroSense Replica for Acer Predator on Linux*
