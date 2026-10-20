#!/usr/bin/env python3
# zenctl.py - Zen Control tray + window (NitroSense-style). Fan: Auto / Quiet / Max + speedometer.
import json, os, socket, sys, math
from pathlib import Path
from PyQt5.QtCore import Qt, QRectF, QTimer, pyqtProperty
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QFont, QBrush, QLinearGradient
from PyQt5.QtWidgets import (QAction, QActionGroup, QApplication, QLabel, QMenu,
                             QPushButton, QHBoxLayout, QSizePolicy, QSystemTrayIcon,
                             QVBoxLayout, QWidget)

SOCK = "/run/zencontrol/zen.sock"
MAXF = "/run/zencontrol/maxfan.flag"
QUIETF = "/run/zencontrol/quietfan.flag"
STATE = "/run/zencontrol/state.json"

FAN_COLORS = {"auto": "#a4c6bd", "quiet": "#a6b4c5", "max": "#dc8c8c", "off": "#73869c"}
MODE_COLORS = FAN_COLORS
MENU_STYLE = """
    QMenu { background:#111111; color:#dedede; border:1px solid #383838;
            padding:8px; font-family:'DejaVu Sans'; font-size:10pt; }
    QMenu::item { padding:10px 30px; border-radius:4px; }
    QMenu::item:selected { background:#242424; color:#a4c6bd; }
    QMenu::item:disabled { color:#929292; }
    QMenu::separator { height:1px; background:#303030; margin:6px 8px; }
"""

def ipc_mode(mode):
    return bool(ipc("mode", mode=mode).get("ok"))

def ipc(cmd, **kw):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.6)
        s.connect(SOCK)
        q = {"cmd": cmd}
        q.update(kw)
        s.sendall(json.dumps(q).encode())
        b = b""
        while True:
            c = s.recv(4096)
            if not c:
                break
            b += c
        s.close()
        try:
            return json.loads(b)
        except Exception:
            return {}
    except Exception:
        return {}

def hwmon(name):
    try:
        for h in Path("/sys/class/hwmon").iterdir():
            if (h / "name").read_text().strip() == name:
                return h
    except Exception:
        pass
    return None

def temps():
    out = {"cpu": None, "gpu": None}
    for n in ("coretemp", "k10temp"):
        h = hwmon(n)
        if not h:
            continue
        mx = None
        for f in h.glob("temp*_input"):
            try:
                v = float(f.read_text()) / 1000.0
                mx = v if mx is None else max(mx, v)
            except Exception:
                pass
        if mx is not None:
            out["cpu"] = mx if out["cpu"] is None else max(out["cpu"], mx)
    try:
        p = os.popen("nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits")
        v = p.read().strip()
        p.close()
        if v:
            out["gpu"] = float(v)
    except Exception:
        pass
    return out

def fans():
    h = hwmon("acer")
    out = {}
    if not h:
        return out
    for f in h.glob("fan*_input"):
        try:
            out[f.name] = int(f.read_text())
        except Exception:
            pass
    return out

def speed_color(rpm, max_rpm=6000):
    """Color shows measured speed, independently of the selected mode."""
    fraction = max(0, rpm) / max_rpm if max_rpm > 0 else 0
    if fraction < 0.40:
        return QColor("#91c7a3")
    if fraction < 0.70:
        return QColor("#dbbb78")
    return QColor("#df8585")

def icon(color, size=64):
    """Render a compact fan mark that remains legible in the system tray."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = float(size)
    c = s / 2
    p.setPen(QPen(QColor(color), max(1, int(s / 32))))
    p.setBrush(QColor("#101010"))
    shell = QPainterPath()
    for i in range(6):
        angle = math.radians(60 * i - 30)
        x, y = c + s * .44 * math.cos(angle), c + s * .44 * math.sin(angle)
        if i == 0:
            shell.moveTo(x, y)
        else:
            shell.lineTo(x, y)
    shell.closeSubpath()
    p.drawPath(shell)

    blade = QPainterPath()
    blade.moveTo(0, -s * 0.08)
    blade.cubicTo(s * 0.02, -s * 0.30, s * 0.23, -s * 0.36, s * 0.27, -s * 0.19)
    blade.cubicTo(s * 0.30, -s * 0.08, s * 0.17, -s * 0.01, 0, s * 0.05)
    blade.closeSubpath()
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.save()
    p.translate(c, c)
    for angle in (0, 120, 240):
        p.save()
        p.rotate(angle)
        p.drawPath(blade)
        p.restore()
    p.restore()

    p.setBrush(QColor("#e8eef8"))
    p.setPen(QPen(QColor("#101722"), max(1, int(s / 18))))
    p.drawEllipse(int(c - s * 0.115), int(c - s * 0.115), int(s * 0.23), int(s * 0.23))
    p.end()
    return QIcon(pm)

class Speedometer(QWidget):
    def __init__(self, label, max_rpm=6000, parent=None):
        super().__init__(parent)
        self.label = label
        self.max_rpm = max_rpm
        self.value = 0
        self._animated_value = 0
        self.setMinimumSize(176, 202)
        self.setStyleSheet("background:transparent;")

    @pyqtProperty(float)
    def animatedValue(self):
        return self._animated_value

    @animatedValue.setter
    def animatedValue(self, v):
        self._animated_value = v
        self.update()

    def setValue(self, rpm):
        self.value = rpm
        self.animatedValue = rpm

    def getPercentage(self):
        if self.max_rpm > 0:
            return min(int(self._animated_value / self.max_rpm * 100), 100)
        return 0

    def paintEvent(self, e):
        """Separate ring, numeric readout, unit and footer into fixed bands."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        accent = speed_color(self.value, self.max_rpm)
        p.setBrush(QColor("#141414"))
        p.setPen(QPen(QColor("#303030"), 1))
        p.drawRoundedRect(1, 1, w - 2, h - 2, 8, 8)
        p.setPen(accent)
        p.setFont(QFont("DejaVu Sans", 9, QFont.DemiBold))
        p.drawText(16, 12, w - 32, 22, Qt.AlignLeft | Qt.AlignVCenter, self.label)

        diameter = min(w - 36, h - 96)
        cx, cy = w / 2, 44 + diameter / 2
        ring = QRectF(cx - diameter / 2, cy - diameter / 2, diameter, diameter)
        pct = max(0.0, min(self._animated_value / self.max_rpm, 1.0)) if self.max_rpm else 0
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#292929"), 4, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(ring, 225 * 16, -270 * 16)
        if pct:
            p.setPen(QPen(accent, 4, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(ring, 225 * 16, -round(270 * pct * 16))
        # No needle or hub occupies the number/unit area.
        value_font = QFont("DejaVu Sans Mono", 22, QFont.Bold)
        value_font.setPixelSize(min(30, int(diameter * .22)))
        p.setFont(value_font)
        p.setPen(accent)
        p.drawText(QRectF(12, cy - 24, w - 24, 36), Qt.AlignCenter,
                   f"{int(self._animated_value):,}")
        p.setFont(QFont("DejaVu Sans", 8))
        p.setPen(QColor("#929292"))
        p.drawText(QRectF(12, cy + 16, w - 24, 19), Qt.AlignCenter, "RPM")
        p.setPen(QPen(QColor("#303030"), 1))
        p.drawLine(16, h - 40, w - 16, h - 40)
        p.setFont(QFont("DejaVu Sans Mono", 8))
        p.setPen(accent)
        p.drawText(16, h - 33, w - 32, 25, Qt.AlignCenter,
                   f"{round(pct * 100):02d}% OF {self.max_rpm:,} RPM")
        p.end()

class TempCard(QWidget):
    def __init__(self, title, icon_char, color, parent=None):
        super().__init__(parent)
        self.title = title
        self.icon_char = icon_char
        self.color = color
        self.value = None
        self.setFixedHeight(92)
        self.setStyleSheet("""
            TempCard {
                background: #181818;
                border: 1px solid #303030;
                border-radius: 12px;
            }
        """)

    def setValue(self, temp):
        self.value = temp
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()

        # Background
        bg_gradient = QLinearGradient(0, 0, 0, h)
        bg_gradient.setColorAt(0, QColor("#141414"))
        bg_gradient.setColorAt(1, QColor("#141414"))
        p.setBrush(QBrush(bg_gradient))
        p.setPen(QPen(QColor("#303030"), 1))
        p.drawRoundedRect(1, 1, w - 2, h - 2, 11, 11)

        # Top accent bar
        accent_gradient = QLinearGradient(0, 0, w, 0)
        accent_gradient.setColorAt(0, QColor(self.color))
        accent_gradient.setColorAt(1, QColor(self.color).lighter(130))
        p.setBrush(QBrush(accent_gradient))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(2, 2, w - 4, 4, 9, 9)

        # Compact vector-style sensor marker (avoids font/emoji differences).
        p.setBrush(QColor(self.color))
        p.setPen(Qt.NoPen)
        p.drawEllipse(12, 14, 10, 10)

        # Title
        p.setPen(QColor("#929292"))
        p.setFont(QFont("Segoe UI", 8, QFont.Medium))
        p.drawText(30, 22, self.title + " / THERMAL")

        # Temperature value
        if self.value is not None:
            p.setPen(QColor("#ffffff"))
            p.setFont(QFont("Segoe UI", 24, QFont.Bold))
            p.drawText(0, 30, w, 40, Qt.AlignHCenter, f"{self.value:.0f}")
            p.setPen(QColor("#929292"))
            p.setFont(QFont("Segoe UI", 9))
            p.drawText(0, 60, w, 25, Qt.AlignHCenter, "°C")
        else:
            p.setPen(QColor("#777777"))
            p.setFont(QFont("Segoe UI", 18, QFont.Bold))
            p.drawText(0, 30, w, 40, Qt.AlignHCenter, "—")
            p.setPen(QColor("#777777"))
            p.setFont(QFont("Segoe UI", 9))
            p.drawText(0, 60, w, 25, Qt.AlignHCenter, "°C")

class ModeButton(QPushButton):
    def __init__(self, mode, label, color, parent=None):
        super().__init__(label, parent)
        self.mode = mode
        self.color = color
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(38)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFont(QFont("Segoe UI", 10, QFont.DemiBold))
        self.updateStyle()

    def updateStyle(self):
        if self.isChecked():
            self.setStyleSheet(f"""
                QPushButton {{
                    background: #181818;
                    border: 2px solid {self.color};
                    border-radius: 8px;
                    color: {self.color};
                    padding: 8px 16px;
                }}
            """)
        else:
            self.setStyleSheet(f"""
                QPushButton {{
                    background: #181818;
                    border: 2px solid #303030;
                    border-radius: 8px;
                    color: #929292;
                    padding: 8px 16px;
                }}
                QPushButton:hover {{
                    border-color: {self.color};
                    color: {self.color};
                    background: #181818;
                }}
            """)

    def setChecked(self, checked):
        super().setChecked(checked)
        self.updateStyle()

class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Zen Control")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setMinimumSize(440, 540)
        self.resize(460, 560)
        self.drag_pos = None

        # Keep painting on the top-level surface crisp on X11 and HiDPI.

        self.setStyleSheet("""
            QWidget { background:transparent; color:#dedede; font-family: 'DejaVu Sans'; }
            QLabel { font-size:10pt; }
            QMenu { background:#171717; border:1px solid #303030; color:#d8dee9; padding:6px; }
            QMenu::item { padding: 8px 24px; border-radius: 4px; }
            QMenu::item:selected { background:#2a3a4a; }
            QMenu::separator { height: 1px; background: #303030; margin: 6px 12px; }
        """)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(0)

        # Title bar
        title_bar = QWidget()
        title_bar.setFixedHeight(44)
        title_bar.setStyleSheet("background:transparent;")
        title_layout = QHBoxLayout(title_bar)
        title_layout.setContentsMargins(12, 0, 8, 0)
        title_layout.setSpacing(10)

        # App icon
        icon_label = QLabel()
        icon_label.setPixmap(icon(FAN_COLORS["auto"]).pixmap(30, 30))
        icon_label.setFixedSize(30, 30)
        title_layout.addWidget(icon_label)

        title_stack = QVBoxLayout()
        title_stack.setContentsMargins(0, 0, 0, 0)
        title_stack.setSpacing(0)
        title_label = QLabel("Zen Control")
        title_label.setStyleSheet("font-size:12pt; font-weight:600; color:#e8eef8;")
        subtitle = QLabel("Thermal monitor")
        subtitle.setStyleSheet("font-size:8pt; color:#858585;")
        title_stack.addWidget(title_label)
        title_stack.addWidget(subtitle)
        title_layout.addLayout(title_stack)
        title_layout.addStretch(1)

        # Mode indicator in title bar
        self.title_mode = QLabel("AUTO")
        self.title_mode.setStyleSheet("font-size:8pt; font-weight:bold; color:#8be08a; padding: 2px 8px; background:rgba(139,224,138,0.15); border-radius:4px;")
        self.title_mode.setAlignment(Qt.AlignCenter)
        self.title_mode.setMinimumSize(88, 26)
        title_layout.addWidget(self.title_mode)

        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedSize(28, 28)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.setStyleSheet("""
            QPushButton {
                background:transparent; border:none; color:#929292;
                font-size:12pt; font-weight:bold; border-radius:6px;
            }
            QPushButton:hover {
                background:#c01c28; color:#fff;
            }
        """)
        self.btn_close.clicked.connect(self.hide)
        title_layout.addWidget(self.btn_close)

        main_layout.addWidget(title_bar)

        # Content area
        content = QWidget()
        content.setObjectName("dashboard")
        content.setStyleSheet("QWidget#dashboard { background:#101010; border:1px solid #303030; border-radius:8px; }")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        # Profile status chip
        self.lprof = QLabel("FAN: AUTO")
        self.lprof.setAlignment(Qt.AlignCenter)
        self.lprof.setStyleSheet("""
            background: #181818;
            border: 2px solid #8be08a;
            border-radius: 14px;
            font-weight:600; font-size:13pt; color:#8be08a;
            padding: 10px;
        """)
        self.lprof.setFixedHeight(36)
        lay.addWidget(self.lprof)

        # Temperature cards
        cards = QHBoxLayout()
        cards.setSpacing(12)

        self.cpu_card = TempCard("CPU", "C", FAN_COLORS["auto"])
        self.gpu_card = TempCard("GPU", "G", FAN_COLORS["quiet"])

        cards.addWidget(self.cpu_card)
        cards.addWidget(self.gpu_card)
        lay.addLayout(cards)

        # Fan speedometers
        fan_layout = QHBoxLayout()
        fan_layout.setContentsMargins(0, 2, 0, 0)
        fan_layout.setSpacing(12)

        self.gauge_cpu = Speedometer("CPU FAN", max_rpm=6000)
        self.gauge_gpu = Speedometer("GPU FAN", max_rpm=6000)

        fan_layout.addWidget(self.gauge_cpu)
        fan_layout.addWidget(self.gauge_gpu)
        lay.addLayout(fan_layout)

        # Mode selector
        mode_layout = QHBoxLayout()
        mode_layout.setSpacing(10)

        section = QLabel("FAN MODE")
        section.setMinimumHeight(22)
        section.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        section.setStyleSheet("color:#929292; font-size:9pt; letter-spacing:2px; padding-top:4px;")
        lay.addWidget(section)
        self.mode_auto = ModeButton("auto", "AUTO", FAN_COLORS["auto"])
        self.mode_quiet = ModeButton("quiet", "QUIET", FAN_COLORS["quiet"])
        self.mode_max = ModeButton("max", "MAX", FAN_COLORS["max"])

        self.mode_auto.setChecked(True)

        for btn in (self.mode_auto, self.mode_quiet, self.mode_max):
            btn.toggled.connect(lambda checked, m=btn.mode: self._on_mode_change(m, checked))
            mode_layout.addWidget(btn)

        self.mode_buttons = {"auto": self.mode_auto, "quiet": self.mode_quiet, "max": self.mode_max}
        lay.addLayout(mode_layout)

        main_layout.addWidget(content, 1)
        self.refresh({"cpu": None, "gpu": None}, {}, "auto")

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#080808"))
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.LeftButton and self.drag_pos:
            self.move(event.globalPos() - self.drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self.drag_pos = None
        event.accept()

    def _on_mode_change(self, mode, checked):
        if not checked:
            return
        for m, btn in self.mode_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(m == mode)
            btn.blockSignals(False)
        ipc_mode(mode)

    def refresh(self, t, f, fan_mode):
        self.cpu_card.setValue(t["cpu"])
        self.gpu_card.setValue(t["gpu"])

        if f:
            for k, v in sorted(f.items()):
                kl = k.lower()
                if "fan1" in kl or "cpu" in kl:
                    self.gauge_cpu.setValue(v)
                elif "fan2" in kl or "gpu" in kl:
                    self.gauge_gpu.setValue(v)
                else:
                    if self.gauge_cpu.value == 0:
                        self.gauge_cpu.setValue(v)
                    elif self.gauge_gpu.value == 0:
                        self.gauge_gpu.setValue(v)

        mode = fan_mode

        for m, btn in self.mode_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(m == mode)
            btn.blockSignals(False)

        mode_text = {"auto": "Automatic cooling", "quiet": "Quiet cooling", "max": "Maximum cooling"}[mode]
        color = FAN_COLORS[mode]
        self.lprof.setText(mode_text)
        self.lprof.setStyleSheet(f"""
            background: #181818;
            border: 1px solid {color};
            border-radius: 4px;
            font-weight:600; font-size:11pt; color:{color};
            padding: 6px;
        """)

        self.title_mode.setText(mode.upper())
        self.title_mode.setStyleSheet(f"""
            font-size:8pt; font-weight:bold; color:{color};
            padding: 2px 8px; background:#191919; border:1px solid {color};
            border-radius:4px;
        """)

def banner(t, f, mode):
    tips = ["Zen Control", "Fan: %s" % mode.upper()]
    for k, v in (("CPU", t["cpu"]), ("GPU", t["gpu"])):
        tips.append("%s %s C" % (k, ("%.0f" % v) if v is not None else "-"))
    if f:
        tips.append("fans: " + " ".join("%s=%s rpm" % (k, v) for k, v in sorted(f.items())))
    else:
        tips.append("fans: n/a")
    return " | ".join(tips)

def main():
    headless = "--headless" in sys.argv
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(sys.argv)
    app.setFont(QFont("DejaVu Sans", 9))
    app.setWindowIcon(icon(FAN_COLORS["auto"]))
    app.setQuitOnLastWindowClosed(False)
    if headless:
        app.setQuitOnLastWindowClosed(False)
    win = Window()
    if not headless:
        win.show()

    tray = QSystemTrayIcon()
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray.setIcon(icon(FAN_COLORS["auto"]))
        tray.show()

    menu = QMenu()
    menu.setStyleSheet(MENU_STYLE)
    mode_group = QActionGroup(menu)
    mode_group.setExclusive(True)

    menu_title = QAction("ZEN CONTROL", menu)
    menu_title.setEnabled(False)
    menu.addAction(menu_title)
    menu.addSeparator()

    auto_action = QAction("Auto", menu)
    auto_action.setCheckable(True)
    auto_action.setChecked(True)
    auto_action.setIcon(icon(FAN_COLORS["auto"], 32))
    mode_group.addAction(auto_action)
    auto_action.triggered.connect(lambda _: set_fan_mode("auto"))
    menu.addAction(auto_action)

    quiet_action = QAction("Quiet", menu)
    quiet_action.setCheckable(True)
    quiet_action.setIcon(icon(FAN_COLORS["quiet"], 32))
    mode_group.addAction(quiet_action)
    quiet_action.triggered.connect(lambda _: set_fan_mode("quiet"))
    menu.addAction(quiet_action)

    max_action = QAction("Max", menu)
    max_action.setCheckable(True)
    max_action.setIcon(icon(FAN_COLORS["max"], 32))
    mode_group.addAction(max_action)
    max_action.triggered.connect(lambda _: set_fan_mode("max"))
    menu.addAction(max_action)

    menu.addSeparator()
    show = QAction("Open Zen Control", menu)
    show.setIcon(icon(FAN_COLORS["auto"], 32))
    show.triggered.connect(lambda: (win.show(), win.raise_()))
    menu.addAction(show)
    exit_ = QAction("Exit", menu)
    exit_.triggered.connect(app.quit)
    menu.addAction(exit_)

    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: (win.show(), win.raise_(), win.activateWindow())
                           if reason == QSystemTrayIcon.Trigger else None)

    def set_fan_mode(mode):
        auto_action.blockSignals(True)
        quiet_action.blockSignals(True)
        max_action.blockSignals(True)
        auto_action.setChecked(mode == "auto")
        quiet_action.setChecked(mode == "quiet")
        max_action.setChecked(mode == "max")
        auto_action.blockSignals(False)
        quiet_action.blockSignals(False)
        max_action.blockSignals(False)

        for m, btn in win.mode_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(m == mode)
            btn.blockSignals(False)

        ipc_mode(mode)

    def poll():
        t = temps()
        f = fans()
        state = ipc("status")
        max_on = bool(state.get("max", False))
        quiet_on = bool(state.get("quiet", False))
        if max_on:
            mode = "max"
        elif quiet_on:
            mode = "quiet"
        else:
            mode = "auto"
        win.refresh(t, f, mode)
        auto_action.blockSignals(True)
        quiet_action.blockSignals(True)
        max_action.blockSignals(True)
        auto_action.setChecked(mode == "auto")
        quiet_action.setChecked(mode == "quiet")
        max_action.setChecked(mode == "max")
        auto_action.blockSignals(False)
        quiet_action.blockSignals(False)
        max_action.blockSignals(False)
        tray.setToolTip(banner(t, f, mode))
        tray.setIcon(icon(FAN_COLORS[mode]))

    poll()
    timer = QTimer()
    timer.timeout.connect(poll)
    timer.start(2000)

    if headless:
        QTimer.singleShot(900, app.quit)
    return app.exec_()

if __name__ == "__main__":
    sys.exit(main())
