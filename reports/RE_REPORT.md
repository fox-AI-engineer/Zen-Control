# Zen Control — Reverse Engineering Report
Target: **Acer Nitro ANV15-52** ("Zen") · BIOS V1.53 · board `Sportage_RTH` (RPLL52)
Kernel 7.1.5+kali-amd64 (acer_wmi, predator_v4=1) · root shell · Secure Boot OFF
Date: 2026-09-19 · Pod: /home/zentrix/Desktop/...

## Scope
Understand how Acer Nitro firmware implements cooling (EC + WMI + profiles), confirm on THIS exact
board, and produce everything needed to build a NitroSense-style replica with a userspace governor.

## 1. ACPI / firmware layout (what's actually on this machine)
Tables dumped from /sys/firmware/acpi/tables and disassembled with iasl (acpica-tools).
All under `\_SB_.PC00.LPCB.EC0_` etc:

- **EC0** (`PNP0C09`) at `\_SB_.PC00.LPCB.EC0_`; EC-RAM mailbox ERAM `OperationRegion ERAM, SystemMemory, 0xFE708500, 0x0100` with 256-byte field map (CTMP GTMP CPUF GPUF ...).
- **WMI devices (PNP0C14):**
  - `WMID` (`\_SB_.PC00.WMID`, UID WMID) with **WMID_GUID1 (61EF69EA-...-C321... wait confirm)**
  - `WFDE` (`\_SB_.PC00.WFDE`, UID "DSarDev" hmm annotated "WFTE") — the **Predator/DSAR** WMI with `_WDG` buffer of 2 GUIDs: `61EF69EA-865C-4BC3-A502-A0DEBA0CB531` (SetGamingMiscSetting; cmd 0x0B profile) and `7A4DDFE7-5B5D-40B4-8595-4408E0CC7F56` (V4 gaming settings; cmd 0x04 predator fan speed... verify). Its method `WMBP`/`WMAP` dispatch on `MTID`.
  - `WFPE` (`\_SB_.PC00.WFPE`, UID "FanCtrl") — fan control WMI (`_WDG 0x0140` = 16 objects) with `WMTC`... `WMBK` etc. (Key/fan dispatch).
- The physical register encoding (from Field in SSDT10 SSDT / SSDT9 UBTC + DSDT):
  - **ERAM `OperationRegion(SystemMemory, 0xFE708500, 0x100)`** — the EC-RAM window (mirror).
  - EC mailbox: `MUTW`/`MUTX` + `WSMI(CFB, DAFB)` → `EC0_.M_CMDS/EC0ERAM` battery mailbox (0xFE708B00 EUBC: CTL0-7 MGI0-F MGO0-F + P1DI/P2DI/TCP1 etc = EC command mailbox?) — this is the **generic Acer EC mailbox** driven by WMI; NitroSense's profile write goes through AcerGamingFunction → OSMI/WSMI → EC.
  - pid9 (SSDT9 "UBTC") mounts the **Predator V4 WMI** calling into EC via `EC0.GBL0/GBL1/GBL2` + `CTL0/MGI0/MGO0` mailbox methods.

Overall stack (Windows):
```
NitroSense → Acer Gaming Service → WMI AcerGamingFunction (PNP0C14 GUID 61EF69EA / 7A4DDFE7)
  → WSMI mailbox (EC ERAM EUBC CTL/MGI/MGO) → EC (EC-RAM 0xFE708500) → fans + temps
```
Linux does the equivalent via `acer_wmi predator_v4=1` → `platform_profile` + hwmon sensors.

## 2. Live probes (what we measured on this board)
- `acer_wmi predator_v4=1` loads clean; **`platform_profile` + `platform_profile_choices` appear**
  with **5 choices**: `low-power quiet balanced balanced-performance performance`.
- Profile switching WORKS (verified by writing each + reading back; and by GBL/EC sampling);
  `platform_profile` is the high-level actuator. There is a quirk note: first write of
  `performance` may be rejected by firmware (predator_v4 builds reject turbo writes on some
  models; we got success after first enabling — record details).
- Acer hwmon (`/sys/class/hwmon/hwmon8` = acer): `temp1/2/3`, `fan1_input`, `fan2_input` all
  present. NO `pwm*` on this kernel/module config for this model → manual fan is NOT exposed
  through the standard hwmon interface here (see backend gap §4).
- EC map validated live (via /sys/kernel/debug/ec/ec0/io):
  - 0x58 `CTMP` CPU temp (EC) — observed FLAT 25 C on this board even at CPU 82 C → stale,
    don't rely on it. (Known Nitro quirk: EC CPU temp pin not wired.)
  - 0x59 `GTMP` GPU temp — **tracks NVIDIA exactly** (60 C idle ↔ 77 C burn).
  - 0x5C:0x5D `CPUF` CPU fan RPM (BE16); 0x6A:0x6B `GPUF` GPU fan RPM (BE16); hwmon mirrors.
  - 0x54 low nibble `FANT` fan/thermal mode; 0xF5 `NPWM` manual PWM register (0 when auto).

## 3. Predator V4 WMI / profile semantics (from ACPI)
- WMI device dispatch: `METHOD_ID` in `Arg1` (MTID/CTID task ids) → `WSMI/OSMI` → EC mailbox.
- **Profile set** = `SetGamingMiscSetting(METHOD_ID 0x0B? verify against acer-wmi upstream)`
  map: 0=low-power 1=quiet 2=balanced 3=balanced-performance 4=performance. EC FANT 0x54:
  0=turbo 1=balanced-perf 2=balanced 3=quiet 4=low-power (nibble, from DSDT Profile Case).
- **Predator V4** `SetGamingMiscSetting` also configures PL1/PL2 (power limits) + boosts;
  V4 devices additionally expose OC_1/OC_2 and manual fan via `SetGamingFanSpeed`/misc mailbox
  (used by NitroSense manual fan; handled in acer-wmi only under the `quirk_acer_predator_v4`
  DMI entry — see §4).

## 4. Backend gap (why manual fan isn't available here — and the fix)
`acer_wmi` hwmon (predator_v4) supports manual fan only via `pwm1/pwm2` attributes whose
exposure is gated by the **DMI quirk `quirk_acer_predator_v4`** (predator_v4 parameter only turns
on `platform_profile` + sensors on this kernel). Your DMI is `Sportage_RTH` (ANV15-52), which the
upstream quirk does NOT yet match (it matches ANV15-51 boards). Hence: temp+fan RPM work, but
**pwm (manual % control) is unavailable**.

Three ways to get NitroSense-style MANUAL fan control:
- **A) Kernel quirk patch (most faithful):** add a DMI match `ANV15-52/Sportage_RTH` to
  `acer-wmi` `quirk_acer_predator_v4` (one line per board, like the predator_v4 param), rebuild
  just the `acer_wmi` module (Secure Boot OFF → DKMS/direct build OK), reload. → full
  NitroSense manual fan curve via standard hwmon pwm1/pwm2. Recommended.
- **B) WMI bridge abusing existing mailbox:** call `SetGamingFanSpeed`/misc WMI ourselves via a
  small acpi_call-style module + python. More reverse-engineering; no kernel rebuild, but the EC
  fan R/W semantics on Nitro V are exactly the "pwm vs throttling" antipattern the Linux-NitroSense
  crew hit (EC writes unreliable, WMI-only path). Risky.
- **C) Profile-only governor (safe fallback, always available):** the replica drives only
  `platform_profile` (works NOW) + reads temp/fan; the EC handles the curve. Manual % is skipped.
  Guaranteed safe, no rebuild; the profile still meaningfully steers cooling on this board.

Plan picks **A (primary) → C (guaranteed fallback)**, with B dropped because the community
(WMI/EC work: jlnoe´s note, Acer-provided quirk, acpi_call setups) shows B is where EC deadlock/
unreliability lives on Nitro V. Note: even with A, ANV15-52 may not be able to hit real `performance`
(0x53 profile check / PL limits) — the replica must fall back to `balanced-performance` gracefully.

## 5. Rough EC fan/temp correlation observed during sweep (idle → CPU+GPU burn → cooldown)
- GPU temp (0x59) tracks nvidia-smi; GPU fan RPM (0x6A BE16) and CPU fan (0x5C) rise with it.
- At cool idle EC keeps floor (~2310 / ~2610 RPM) regardless of profile — profile only shifts the
  curve, so a governor must own the temp→speed decision above EC idle floor.
- NPWM 0xF5=0 throughout on this board (auto).

# Deliverable map (Phase 2/3)
- `zen_curves.yaml` per-profile temp→duty curves + relays (from NitroSense behavior + probes).
- `zenhd` root daemon: sensor reader (coretemp + nvidia-smi + EC/hwmon), platform_profile switcher,
  optional manual fan via hwmon pwm (when backend A present), watchdog + auto-restore.
- `zenctl` XFCE tray (PyQt5 system python): profiles, fan mode, live temps/RPM/pwm, notifications.
- systemd unit + autostart .desktop + /etc + /usr/local/bin + /var/log; rollback script.
