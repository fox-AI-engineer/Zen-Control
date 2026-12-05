> **Linuwu-Sense fork.** This copy drives the fans through the `linuwu_sense` kernel
> module (`/sys/devices/platform/acer-wmi/nitro_sense/fan_speed`, `"cpu,gpu"` percent,
> `0,0` = firmware auto) instead of stock `acer_wmi` PWM. No modprobe options are
> installed. On exit the daemon restores `balanced` and hands the fans back to the
> firmware. Logs go to the systemd journal (`journalctl -u zenhd`).

# Zen Control

Zen Control is a Linux cooling controller and NitroSense-style tray interface for Acer Nitro laptops. It provides a privileged system daemon for thermal/fan control and a normal-user PySide6 tray application for monitoring and mode changes.

The current target machine is:

- Acer Nitro ANV15-52
- Board: `Sportage_RTH`
- Acer WMI `predator_v4` fan path
- Linux hwmon PWM channels `pwm1` and `pwm2`

## Features

- Auto, Quiet, and Max fan modes
- CPU/GPU temperatures and CPU/GPU fan RPM gauges
- Temperature-based fan curves
- Acer WMI/hwmon PWM control for both fans
- Thermal watchdog and Balanced restore on daemon exit
- Normal-user tray controls through a permissioned Unix socket
- systemd startup for the daemon and desktop autostart for the tray

## Architecture

```text
zenctl.py (normal desktop user)
        │
        │ /run/zencontrol/zen.sock
        ▼
zenhd.py (root systemd service)
        │
        ├── Acer WMI / hwmon PWM
        ├── platform_profile
        └── thermal curve governor
```

The tray is deliberately not run with `sudo`. The daemon remains privileged, while the `zencontrol` system group grants the desktop user access only to the daemon IPC endpoint.

## Install

Run from this directory as root or through `sudo`:

```bash
sudo ./install.sh
```

The installer:

1. Installs the daemon, configuration, systemd unit, and tray autostart entry.
2. Creates the `zencontrol` group and adds the invoking desktop user to it.
3. Configures Acer WMI with:

   ```text
   predator_v4=1 force_caps=0x1c00
   ```

4. Enables and starts `zenhd.service`.

Log out and back in once after the first installation so the desktop session receives the new group membership.

## Usage

The tray starts automatically after login. It can also be launched manually:

```bash
/usr/bin/python3 /usr/local/bin/zenctl.py
```

Useful checks:

```bash
systemctl status zenhd.service
ls /sys/class/hwmon/hwmon*/pwm1
cat /sys/class/hwmon/hwmon*/fan1_input
```

The service log is available through:

```bash
journalctl -u zenhd.service -f
```

## Remove or roll back

```bash
sudo ./uninstall.sh
```

The installer creates timestamped backups under `/var/backups/zencontrol/` before replacing system files.

## Repository layout

```text
usr_local_bin/       Daemon and PySide6 tray application
usr_local_lib/       Python package namespace
etc/                 Curves, systemd unit, modprobe config, desktop entry
kernel/              Optional acer-wmi source patch
tools/               PWM probe and patched-module build helpers
docs/                PWM and implementation decisions
reports/             Reverse-engineering notes
install.sh           System installation
uninstall.sh         Removal and rollback
```

## Hardware safety

The Acer WMI/hwmon interface is model-specific. Do not apply raw EC offsets from older Nitro models to this laptop. The project uses the kernel's Acer WMI path and standard hwmon PWM files wherever available.

The `kernel/` patch and `tools/build_patched_acer_wmi.sh` are research/build artifacts. The normal installation uses the stock `acer_wmi` module with the model-specific capability parameters from `etc/modprobe.d/zencontrol-acer-wmi.conf`.

## Development checks

```bash
python3 -m py_compile usr_local_bin/zenhd.py usr_local_bin/zenctl.py
bash -n install.sh uninstall.sh tools/*.sh
systemd-analyze verify etc/systemd/system/zenhd.service
```

Quiet uses a gentler temperature curve with a 20% minimum command, slow downward
adjustments, and immediate increases as components get hotter. It reaches full
cooling at 90°C CPU or 85°C GPU; the thermal watchdog always takes priority.
Actual noise and minimum stable fan speed depend on the laptop firmware.

Gauge colors follow measured RPM relative to the displayed 6,000 RPM reference:
green below 40%, amber from 40% to below 70%, and red at 70% or higher. This is a
speed indicator, not a temperature alarm or a direct PWM reading.

Run the hardware-isolated thermal decision tests with:

```bash
python3 -m unittest discover -s tests
```

Hardware behavior must also be validated on the target laptop.

To preview the compact matte-black dashboard and tray menu with sample readings (without
contacting the fan daemon):

```bash
QT_QPA_PLATFORM=offscreen python3 tools/preview_ui.py /tmp/zen-ui.png
```

The renderer saves the dashboard and a matching `zen-ui-menu.png` preview.
