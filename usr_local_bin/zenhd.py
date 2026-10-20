#!/usr/bin/env python3
# zenhd.py - Zen Control cooling governor daemon (Phase 2, NitroSense-style replica).
# Reads hwmon temps + fans (acer + coretemp/k10temp + nvidia-smi), maps temp -> duty
# with intra + inter hysteresis and rate limiting, actuates platform_profile when the
# kernel exposes it (this board: predator_v4 present) else attempts pwm1/2, watchdog
# forces performance above ceiling, auto-restores balanced on exit/crash, unix-socket
# JSON IPC for the Zen Control tray.
import atexit, argparse, grp, json, logging, os, signal, socket, sys, threading, time, yaml
from pathlib import Path
V = "0.1.0"
RUN = "/run/zencontrol"
SOCK = RUN + "/zen.sock"
PIDF = RUN + "/zenhd.pid"
CONF = "/etc/zencontrol/zen_curves.yaml"
LOGF = "/var/log/zencontrol/zenhd.log"
PP = "/sys/firmware/acpi/platform_profile"
PPC = "/sys/firmware/acpi/platform_profile_choices"
PROFS = ["low-power", "quiet", "balanced", "balanced-performance", "performance"]
BAL = "balanced"
HYST = 1.0
RATE_WIN = 5.0
RATE_MAX = 15.0
WATCH_CPU = 95.0
WATCH_GPU = 90.0
MAXF = "/run/zencontrol/maxfan.flag"
BALANCEDF = "/run/zencontrol/balancedfan.flag"
QUIETF = "/run/zencontrol/quietfan.flag"
QUIET_CURVE = {"cpu": [[45, 20], [60, 25], [70, 38], [80, 65], [90, 100]],
               "gpu": [[45, 20], [55, 25], [65, 38], [75, 65], [85, 100]]}
WATCH_N = 12
WATCH_DUTY = 12.0
RESTORE = 12.0
SAMPLE = 1.0
def log_setup():
    os.makedirs("/var/log/zencontrol", exist_ok=True)
    logging.basicConfig(filename=LOGF, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
def rd(p):
    try:
        return Path(p).read_text().strip()
    except Exception:
        return None
def wr(p, v):
    try:
        Path(p).write_text(v)
        return True
    except Exception:
        return False

def prepare_runtime():
    """Create runtime IPC files with group access for the desktop client."""
    os.makedirs(RUN, mode=0o770, exist_ok=True)
    try:
        os.chmod(RUN, 0o770)
        gid = grp.getgrnam("zencontrol").gr_gid
        if os.geteuid() == 0:
            os.chown(RUN, 0, gid)
    except (OSError, KeyError):
        # The systemd unit normally creates this directory with the right
        # group. Keep standalone/manual runs functional if the group is absent.
        pass

def set_flag(path, enabled):
    """Set or clear a mode flag with stable group ownership and permissions."""
    if not enabled:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        return False
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o660)
    os.close(fd)
    try:
        os.chmod(path, 0o660)
        os.chown(path, 0, grp.getgrnam("zencontrol").gr_gid)
    except (OSError, KeyError):
        pass
    return True
def hwmon(name):
    try:
        for h in Path("/sys/class/hwmon").glob("hwmon*"):
            if (h / "name").read_text().strip() == name:
                return h
    except Exception:
        pass
    return None
def temps(m):
    out = []
    if not m:
        return out
    for f in m.glob("temp*_input"):
        try:
            out.append(float(f.read_text()) / 1000.0)
        except Exception:
            pass
    return out
def best_temp(m):
    t = temps(m)
    return max(t) if t else None
def fans(m):
    out = {}
    if not m:
        return out
    for f in m.glob("fan*_input"):
        try:
            out[f.name] = int(f.read_text())
        except Exception:
            pass
    return out
def nvidia_temp():
    try:
        o = os.popen("nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits")
        s = o.read().strip()
        o.close()
        return float(s) if s else None
    except Exception:
        return None
def profile():
    return rd(PP)
def choices():
    c = rd(PPC)
    return c.split() if c else list(PROFS)
def set_profile(p):
    if p in choices():
        return wr(PP, p)
    return False
DUTIES = [("low-power", ["balanced", "quiet"]), ("quiet", ["quiet", "balanced"]),
          ("balanced", ["balanced"]), ("balanced-performance", ["balanced-performance"]),
          ("performance", ["performance"])]
class Curve:
    def __init__(self, pts):
        self.pts = sorted(pts) if pts else []
    def at(self, t):
        p = self.pts
        if not p:
            return 0.0
        if t <= p[0][0]:
            return p[0][1]
        if t >= p[-1][0]:
            return p[-1][1]
        for i in range(1, len(p)):
            if t <= p[i][0]:
                x0, y0 = p[i - 1]
                x1, y1 = p[i]
                return y0 + (t - x0) * (y1 - y0) / (x1 - x0)
        return p[-1][1]
class Governor:
    def __init__(self, curves, acer):
        self.curves = curves
        self.acer = acer
        self.cur = "balanced"
        self.prev_duty = 0.0
        self.t_last = 0.0
        self.t_watch = None
        self.forced = False
        self.quiet_duty = 0.0
    def cpu_temp(self):
        return best_temp(hwmon("coretemp")) or best_temp(hwmon("k10temp"))
    def gpu_temp(self):
        return nvidia_temp()
    def duty(self, prof, cpu, gpu):
        c = self.curves.get(prof, {}) or {}
        cc = Curve(c.get("cpu", []))
        gc = Curve(c.get("gpu", []))
        return max(cc.at(cpu or 0), gc.at(gpu or 0))
    def step(self, now):
        cpu = self.cpu_temp()
        gpu = self.gpu_temp()
        prof = profile()
        if prof not in self.curves:
            prof = "balanced"
        d = self.duty(prof, cpu, gpu)
        hot = (cpu is not None and cpu >= WATCH_CPU) or (gpu is not None and gpu >= WATCH_GPU)

        max_on = os.path.exists(MAXF)
        quiet_on = os.path.exists(QUIETF)

        if max_on:
            self.t_watch = None
            self.forced = False
            set_profile("performance")
            self._set_pwm_both(255)
            return

        if hot and not self.forced:
            if self.t_watch is None:
                self.t_watch = now
            if quiet_on or now - self.t_watch >= WATCH_DUTY:
                self.forced = True
                logging.warning("watchdog: forcing performance")
                set_profile("performance")
                self._set_pwm_both(255)
        if not hot:
            self.t_watch = None
        if self.forced and not hot:
            self.forced = False
            self.t_watch = None
            self.prev_duty = 0.0
            self.t_last = now
            set_profile("balanced")
        if self.forced:
            return
        if quiet_on:
            set_profile("quiet")
            self._set_pwm_quiet(cpu, gpu)
            return
        self.quiet_duty = 0.0
        if now - self.t_last < RATE_WIN:
            return
        nd = max(d, self.prev_duty - RATE_MAX)
        self.set(now, nd)
        self.prev_duty = nd
    def set(self, now, duty):
        thr = int(max(0, min(100, duty)))
        target = "balanced"
        if thr >= 85:
            target = "performance"
        elif thr >= 65:
            target = "balanced-performance"
        elif thr >= 40:
            target = "balanced"
        elif thr >= 20:
            target = "quiet"
        else:
            target = "low-power"
        if target != self.cur:
            if set_profile(target):
                self.cur = target
                self.t_last = now
                logging.info("profile %s duty %d", target, thr)
        if self.acer:
            value = int(thr * 255 / 100)
            for pwm_name in ("pwm1", "pwm2"):
                pwm_path = self.acer / pwm_name
                enable_path = self.acer / (pwm_name + "_enable")
                if pwm_path.exists() and enable_path.exists():
                    wr(str(enable_path), "1")
                    wr(str(pwm_path), str(value))

    def _set_pwm_both(self, value):
        if not self.acer:
            return
        for pwm_name in ("pwm1", "pwm2"):
            pwm_path = self.acer / pwm_name
            enable_path = self.acer / (pwm_name + "_enable")
            if pwm_path.exists() and enable_path.exists():
                wr(str(enable_path), "1")
                wr(str(pwm_path), str(value))

    def _set_pwm_quiet(self, cpu, gpu):
        # Missing CPU telemetry must never be interpreted as an idle machine.
        curve = self.curves.get("quiet", QUIET_CURVE)
        requested = 100.0 if cpu is None else max(
            Curve(curve.get("cpu", QUIET_CURVE["cpu"])).at(cpu),
            Curve(curve.get("gpu", QUIET_CURVE["gpu"])).at(gpu or 0), 20.0)
        # Increase immediately; reduce slowly to avoid audible speed hunting.
        self.quiet_duty = min(100.0, max(requested, self.quiet_duty - 3.0))
        self._set_pwm_both(round(self.quiet_duty * 255 / 100))
def restore():
    set_profile("balanced")
    logging.info("restored balanced")

def cleanup_runtime():
    restore()
    for path in (SOCK, PIDF):
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
def serve(sock):
    conn, _ = sock.accept()
    with conn:
        b = conn.recv(256).decode()
        try:
            q = json.loads(b)
        except Exception:
            q = {}
        out = {"v": V, "profile": profile(), "choices": choices(), "max": os.path.exists(MAXF), "quiet": os.path.exists(QUIETF)}
        if q.get("cmd") == "mode" and q.get("mode") in ("auto", "quiet", "max"):
            try:
                mode = q["mode"]
                set_flag(MAXF, mode == "max")
                set_flag(QUIETF, mode == "quiet")
                set_flag(BALANCEDF, False)
                out.update(ok=True, max=mode == "max", quiet=mode == "quiet")
            except OSError as error:
                out.update(ok=False, error=str(error))
        if q.get("cmd") == "status":
            out["ok"] = True
        if q.get("cmd") == "set" and q.get("profile") in choices():
            out["ok"] = set_profile(q["profile"])
        if q.get("cmd") == "max":
            try:
                set_flag(MAXF, bool(q.get("on")))
                out["max"] = os.path.exists(MAXF)
            except OSError:
                out["max"] = False
        if q.get("cmd") in ("quiet", "balanced"):
            try:
                set_flag(QUIETF, bool(q.get("on")))
                out["quiet"] = os.path.exists(QUIETF)
                out["balanced"] = out["quiet"]
            except OSError:
                out["quiet"] = False
        conn.sendall(json.dumps(out).encode())
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--foreground", action="store_true")
    a = ap.parse_args()
    log_setup()
    acer = hwmon("acer")
    if not a.foreground:
        try:
            pf = os.fork()
            if pf > 0:
                os._exit(0)
            os.setsid()
        except Exception:
            pass
    try:
        prepare_runtime()
        if os.path.exists(BALANCEDF):
            set_flag(QUIETF, True)
            set_flag(BALANCEDF, False)
        Path(PIDF).write_text(str(os.getpid()))
        try:
            os.unlink(SOCK)
        except Exception:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(SOCK)
        os.chmod(SOCK, 0o660)
        try:
            os.chown(SOCK, 0, grp.getgrnam("zencontrol").gr_gid)
        except (OSError, KeyError):
            pass
        srv.listen(4)
    except Exception as e:
        logging.error("ipc setup failed: %s", e)
        srv = None
    atexit.register(cleanup_runtime)
    signal.signal(signal.SIGTERM, lambda *x: sys.exit(0))
    signal.signal(signal.SIGINT, lambda *x: sys.exit(0))
    curves = {"balanced": {"cpu": [[45, 20], [55, 45], [70, 75], [85, 100]],
                          "gpu": [[40, 25], [55, 55], [70, 85], [85, 100]]},
              "balanced-performance": {"cpu": [[45, 40], [60, 70], [78, 100]],
                                      "gpu": [[40, 45], [60, 80], [78, 100]]},
              "performance": {"cpu": [[40, 60], [60, 90], [72, 100]],
                              "gpu": [[40, 60], [60, 90], [72, 100]]},
              "quiet": QUIET_CURVE,
              "low-power": {"cpu": [[55, 10], [70, 35], [85, 70], [95, 100]],
                            "gpu": [[55, 15], [70, 40], [85, 75], [95, 100]]}}
    try:
        yc = yaml.safe_load(Path(CONF).read_text())
        if isinstance(yc, dict) and (yc.get("profiles") or yc.get("curves")):
            curves = yc.get("profiles") or yc.get("curves")
    except Exception:
        pass
    gov = Governor(curves, acer)
    stop = threading.Event()
    def loop():
        while not stop.is_set():
            gov.step(time.monotonic())
            time.sleep(SAMPLE)
    th = threading.Thread(target=loop, daemon=True)
    th.start()
    srv = srv or socket.socket(socket.AF_UNIX)
    while not stop.is_set():
        try:
            from resource import getrusage
            serve(srv)
        except Exception as e:
            logging.error("serve: %s", e)
            time.sleep(0.5)
    restore()
if __name__ == "__main__":
    main()
