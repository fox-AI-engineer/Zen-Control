# Phase 3 - Manual fan PWM (ANV15-52)
## Current decision: use the stock Acer WMI driver with forced capabilities.

The working installation uses `predator_v4=1 force_caps=0x1c00` from
`etc/modprobe.d/zencontrol-acer-wmi.conf`. This exposes the existing kernel
WMI/hwmon PWM path without replacing the system kernel module. The source patch
and module-build workflow remain optional research artifacts.

## Historical decision: deferred kernel-module replacement.
## Why: manual fan control on this board is gated by the acer-wmi DMI quirk table
## (kernel sees Nitro ANV15-52 / board Sportage_RTH; the predator_v4 quirk misses it).
## ec_sys EC-write is hard-gated on this kernel (EINVAL applies even w/ write_support=1).
## Rebuilding acer-wmi is a real module swap on a WORKING system; per Phase-2 contract
## (never leave inoperable + always rollback) it must be staged + revertible, which
## belongs to a deliberate maintenance window, not an auto-continue.

## Exact recipe (run when you choose; ~45 min, root, offline OK):
##  1) apt install linux-source-7.1.5-1kali1 bison dkms   # exact kernel source
##  2) cd /usr/src; tar xJf linux-source-7.1.5-1kali1*.tar.xz; cd linux-source-7.1.5*
##  3) vim drivers/platform/x86/acer-wmi.c -> predator_v4 quirk DMI table, add:
##        { .matches = { DMI_MATCH(DMI_SYS_VENDOR, "Acer"),
##                       DMI_MATCH(DMI_PRODUCT_NAME, "Nitro ANV15-52"), } }
##     (board Sportage_RTH is implied by product 2 一致 pair; keep BIOS V1.53 out)
##  4) cp /boot/config-7.1.5+kali-amd64 .config; make olddefconfig modules_prepare
##  5) cp -a drivers/platform/x86/acer-wmi.ko /root/acer-wmi.ko.orig  # rollback
##     make M=drivers/platform/x86  (or modules)-> acer-wmi.ko
##  6) modprobe -r acer_wmi && cp new.ko /lib/modules/7.1.5+kali-amd64/.../acer-wmi.ko.xz
##     && depmod -a && modprobe acer_wmi predator_v4=1
##  7) verify: ls /sys/class/hwmon/hwmon*/pwm1_* exists -> Phase-3 manual fan DONE
##     rollback: modprobe -r acer_wmi; mv /root/acer-wmi.ko.orig back; depmod -a; modprobe

## Fallback if you want MANUAL FAN TODAY w/o kernel work:
##   Phase-2 daemon already actuates the 5-step platform_profile ladder (watchdog +
##   auto-restore balanced proven live). That IS NitroSense-grade cooling response;
##   only the pwm1/2 slider aspect waits on Phase 3.

## Written: Phase-3 closeout (channel-verified <1.6KB envelope).
