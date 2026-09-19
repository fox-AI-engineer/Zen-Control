#!/usr/bin/env python3
# zenctl.py - Zen Control tray + window (NitroSense-style). Fan: Auto / Balanced / Max + speedometer.
import json, os, socket, sys, math
from pathlib import Path
from PyQt5.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, pyqtProperty
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QFont, QBrush, QLinearGradient, QRadialGradient
from PyQt5.QtWidgets import (QAction, QActionGroup, QApplication, QLabel, QMenu,
                             QPushButton, QHBoxLayout, QSizePolicy, QSystemTrayIcon,
                             QVBoxLayout, QWidget, QGraphicsDropShadowEffect)

SOCK = "/run/zencontrol/zen.sock"
MAXF = "/run/zencontrol/maxfan.flag"
BALANCEDF = "/run/zencontrol/balancedfan.flag"
STATE = "/run/zencontrol/state.json"

FAN_COLORS = {"auto": "#8be08a", "balanced": "#ffd27a", "max": "#ff2d2d", "off": "#999999"}
MODE_COLORS = {"auto": "#8be08a", "balanced": "#ffd27a", "max": "#ff2d2d"}

def ipc_max(on):
    return bool(ipc("max", on=on).get("max") == on)

def ipc_balanced(on):
    return bool(ipc("balanced", on=on).get("balanced") == on)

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

def icon(color, size=64):
    """Render a compact fan mark that remains legible in the system tray."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = float(size)
    c = s / 2
    p.setPen(QPen(QColor("#344257"), max(1, int(s / 32))))
    p.setBrush(QColor("#101722"))
    p.drawEllipse(2, 2, int(s - 4), int(s - 4))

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
        self.setMinimumSize(190, 205)
        self.setStyleSheet("background:transparent;")

        self.anim = QPropertyAnimation(self, b"animatedValue", self)
        self.anim.setDuration(500)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)

    @pyqtProperty(float)
    def animatedValue(self):
        return self._animated_value

    @animatedValue.setter
    def animatedValue(self, v):
        self._animated_value = v
        self.update()

    def setValue(self, rpm):
        self.value = rpm
        self.anim.stop()
        self.anim.setStartValue(self._animated_value)
        self.anim.setEndValue(rpm)
        self.anim.start()

    def getPercentage(self):
        if self.max_rpm > 0:
            return min(int(self._animated_value / self.max_rpm * 100), 100)
        return 0

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        h = self.height()
        cx, cy = w // 2, h // 2 - 5
        r = min(cx, cy) - 12

        # Background arc (track)
        track_rect = (cx - r, cy - r, 2 * r, 2 * r)
        p.setPen(QPen(QColor("#1e2430"), 14, Qt.SolidLine, Qt.FlatCap))
        p.drawArc(*track_rect, 30 * 16, 240 * 16)

        # Value arc with gradient
        if self.max_rpm > 0:
            pct = min(self._animated_value / self.max_rpm, 1.0)
        else:
            pct = 0
        angle = int(240 * pct)

        if pct > 0:
            # Color based on percentage
            if pct < 0.4:
                start_color, end_color = QColor("#8be08a"), QColor("#5cc96a")
            elif pct < 0.7:
                start_color, end_color = QColor("#ffd27a"), QColor("#e6b800")
            else:
                start_color, end_color = QColor("#ff2d2d"), QColor("#cc0000")

            gradient = QLinearGradient(cx - r, cy - r, cx + r, cy + r)
            gradient.setColorAt(0, start_color)
            gradient.setColorAt(1, end_color)

            pen = QPen(QBrush(gradient), 14, Qt.SolidLine, Qt.FlatCap)
            p.setPen(pen)
            p.drawArc(*track_rect, 30 * 16, angle * 16)

        # Tick marks
        p.setPen(QPen(QColor("#3a4354"), 1, Qt.SolidLine))
        for i in range(13):
            tick_angle = 30 + i * 20
            rad = math.radians(tick_angle)
            inner_r = r - 8
            outer_r = r + 2
            x1 = cx + int(inner_r * math.cos(rad))
            y1 = cy - int(inner_r * math.sin(rad))
            x2 = cx + int(outer_r * math.cos(rad))
            y2 = cy - int(outer_r * math.sin(rad))
            p.drawLine(x1, y1, x2, y2)

        # Major tick marks (every 30 degrees)
        p.setPen(QPen(QColor("#5a6a80"), 2, Qt.SolidLine))
        for i in range(9):
            tick_angle = 30 + i * 30
            rad = math.radians(tick_angle)
            inner_r = r - 14
            outer_r = r + 2
            x1 = cx + int(inner_r * math.cos(rad))
            y1 = cy - int(inner_r * math.sin(rad))
            x2 = cx + int(outer_r * math.cos(rad))
            y2 = cy - int(outer_r * math.sin(rad))
            p.drawLine(x1, y1, x2, y2)

        # Needle
        needle_angle = 30 + angle
        rad = math.radians(needle_angle)
        needle_len = r - 18
        nx = cx + int(needle_len * math.cos(rad))
        ny = cy - int(needle_len * math.sin(rad))

        # Needle shadow
        p.setPen(QPen(QColor("#000000"), 4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(cx + 1, cy + 1, nx + 1, ny + 1)

        # Needle body
        p.setPen(QPen(QColor("#ff3333"), 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(cx, cy, nx, ny)

        # Needle center hub
        hub_gradient = QRadialGradient(cx, cy, 10)
        hub_gradient.setColorAt(0, QColor("#ff6666"))
        hub_gradient.setColorAt(1, QColor("#cc0000"))
        p.setBrush(QBrush(hub_gradient))
        p.setPen(QPen(QColor("#444444"), 1))
        p.drawEllipse(cx - 8, cy - 8, 16, 16)

        # Center dot
        p.setBrush(QColor("#ff9999"))
        p.setPen(Qt.NoPen)
        p.drawEllipse(cx - 3, cy - 3, 6, 6)

        # Labels
        p.setPen(QColor("#a0b0cc"))
        p.setFont(QFont("Segoe UI", 9, QFont.Medium))
        p.drawText(0, h - 35, w, 30, Qt.AlignHCenter, self.label)

        # RPM value
        p.setFont(QFont("Segoe UI", 16, QFont.Bold))
        p.setPen(QColor("#e8eef8"))
        p.drawText(0, cy - 35, w, 50, Qt.AlignHCenter, f"{int(self._animated_value):,}")

        p.setFont(QFont("Segoe UI", 9, QFont.Normal))
        p.setPen(QColor("#6a7a90"))
        p.drawText(0, cy - 5, w, 30, Qt.AlignHCenter, "RPM")

        # Percentage
        pct = self.getPercentage()
        pct_color = QColor("#8be08a") if pct < 50 else (QColor("#ffd27a") if pct < 80 else QColor("#ff2d2d"))
        p.setFont(QFont("Segoe UI", 13, QFont.Bold))
        p.setPen(pct_color)
        p.drawText(0, cy + 28, w, 30, Qt.AlignHCenter, f"{pct}%")

class TempCard(QWidget):
    def __init__(self, title, icon_char, color, parent=None):
        super().__init__(parent)
        self.title = title
        self.icon_char = icon_char
        self.color = color
        self.value = None
        self.setFixedHeight(104)
        self.setStyleSheet("""
            TempCard {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #1a2230, stop:1 #141b26);
                border: 1px solid #2a3444;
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
        bg_gradient.setColorAt(0, QColor("#1e2838"))
        bg_gradient.setColorAt(1, QColor("#141b26"))
        p.setBrush(QBrush(bg_gradient))
        p.setPen(QPen(QColor("#2a3444"), 1))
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
        p.setPen(QColor("#8a9ab0"))
        p.setFont(QFont("Segoe UI", 8, QFont.Medium))
        p.drawText(30, 22, self.title)

        # Temperature value
        if self.value is not None:
            p.setPen(QColor("#ffffff"))
            p.setFont(QFont("Segoe UI", 24, QFont.Bold))
            p.drawText(0, 30, w, 40, Qt.AlignHCenter, f"{self.value:.0f}")
            p.setPen(QColor("#6a7a90"))
            p.setFont(QFont("Segoe UI", 9))
            p.drawText(0, 60, w, 25, Qt.AlignHCenter, "°C")
        else:
            p.setPen(QColor("#5a6a80"))
            p.setFont(QFont("Segoe UI", 18, QFont.Bold))
            p.drawText(0, 30, w, 40, Qt.AlignHCenter, "—")
            p.setPen(QColor("#5a6a80"))
            p.setFont(QFont("Segoe UI", 9))
            p.drawText(0, 60, w, 25, Qt.AlignHCenter, "°C")

class ModeButton(QPushButton):
    def __init__(self, mode, label, color, parent=None):
        super().__init__(label, parent)
        self.mode = mode
        self.color = color
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(46)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFont(QFont("Segoe UI", 10, QFont.DemiBold))
        self.updateStyle()

    def updateStyle(self):
        if self.isChecked():
            self.setStyleSheet(f"""
                QPushButton {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 #2d3a4a, stop:1 #1e2a3a);
                    border: 2px solid {self.color};
                    border-radius: 8px;
                    color: {self.color};
                    padding: 8px 16px;
                }}
            """)
        else:
            self.setStyleSheet(f"""
                QPushButton {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 #1a2230, stop:1 #141b26);
                    border: 2px solid #2a3444;
                    border-radius: 8px;
                    color: #8a9ab0;
                    padding: 8px 16px;
                }}
                QPushButton:hover {{
                    border-color: {self.color};
                    color: {self.color};
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 #1f2a3a, stop:1 #182230);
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
        self.setMinimumSize(460, 620)
        self.resize(460, 650)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.drag_pos = None

        # Window shadow effect
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(30)
        shadow.setColor(QColor(0, 0, 0, 180))
        shadow.setOffset(0, 4)
        self.setGraphicsEffect(shadow)

        self.setStyleSheet("""
            QWidget { background:transparent; color:#d8dee9; font-family: 'Segoe UI'; }
            QLabel { font-size:10pt; }
            QMenu { background:#1a2230; border:1px solid #2a3444; color:#d8dee9; padding:6px; }
            QMenu::item { padding: 8px 24px; border-radius: 4px; }
            QMenu::item:selected { background:#2a3a4a; }
            QMenu::separator { height: 1px; background: #2a3444; margin: 6px 12px; }
        """)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(0)

        # Title bar
        title_bar = QWidget()
        title_bar.setFixedHeight(52)
        title_bar.setStyleSheet("background:transparent;")
        title_layout = QHBoxLayout(title_bar)
        title_layout.setContentsMargins(18, 0, 14, 0)
        title_layout.setSpacing(10)

        # App icon
        icon_label = QLabel()
        icon_label.setPixmap(icon("#8be08a").pixmap(30, 30))
        icon_label.setFixedSize(30, 30)
        title_layout.addWidget(icon_label)

        title_stack = QVBoxLayout()
        title_stack.setContentsMargins(0, 0, 0, 0)
        title_stack.setSpacing(0)
        title_label = QLabel("Zen Control")
        title_label.setStyleSheet("font-size:12pt; font-weight:600; color:#e8eef8;")
        subtitle = QLabel("Thermal control")
        subtitle.setStyleSheet("font-size:8pt; color:#6f819a;")
        title_stack.addWidget(title_label)
        title_stack.addWidget(subtitle)
        title_layout.addLayout(title_stack)
        title_layout.addStretch(1)

        # Mode indicator in title bar
        self.title_mode = QLabel("AUTO")
        self.title_mode.setStyleSheet("font-size:8pt; font-weight:bold; color:#8be08a; padding: 2px 8px; background:rgba(139,224,138,0.15); border-radius:4px;")
        self.title_mode.setAlignment(Qt.AlignCenter)
        self.title_mode.setFixedSize(82, 26)
        title_layout.addWidget(self.title_mode)

        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedSize(28, 28)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.setStyleSheet("""
            QPushButton {
                background:transparent; border:none; color:#6a7a90;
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
        content.setStyleSheet("""
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 #141b26, stop:1 #0e141c);
            border-radius: 12px;
        """)
        lay = QVBoxLayout(content)
        lay.setContentsMargins(18, 16, 18, 18)
        lay.setSpacing(12)

        # Profile status chip
        self.lprof = QLabel("FAN: AUTO")
        self.lprof.setAlignment(Qt.AlignCenter)
        self.lprof.setStyleSheet("""
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 #1a2230, stop:1 #141b26);
            border: 2px solid #8be08a;
            border-radius: 14px;
            font-weight:600; font-size:13pt; color:#8be08a;
            padding: 10px;
        """)
        self.lprof.setFixedHeight(48)
        lay.addWidget(self.lprof)

        # Temperature cards
        cards = QHBoxLayout()
        cards.setSpacing(12)

        self.cpu_card = TempCard("CPU", "C", "#8be08a")
        self.gpu_card = TempCard("GPU", "G", "#ffd27a")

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

        self.mode_auto = ModeButton("auto", "AUTO", "#8be08a")
        self.mode_balanced = ModeButton("balanced", "BALANCED", "#ffd27a")
        self.mode_max = ModeButton("max", "MAX", "#ff2d2d")

        self.mode_auto.setChecked(True)

        for btn in (self.mode_auto, self.mode_balanced, self.mode_max):
            btn.toggled.connect(lambda checked, m=btn.mode: self._on_mode_change(m, checked))
            mode_layout.addWidget(btn)

        self.mode_buttons = {"auto": self.mode_auto, "balanced": self.mode_balanced, "max": self.mode_max}
        lay.addLayout(mode_layout)

        main_layout.addWidget(content, 1)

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
        if mode == "auto":
            ipc_max(False)
            ipc_balanced(False)
        elif mode == "balanced":
            ipc_max(False)
            ipc_balanced(True)
        elif mode == "max":
            ipc_max(True)
            ipc_balanced(False)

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

        mode_text = {"auto": "FAN: AUTO", "balanced": "FAN: BALANCED", "max": "MAX FAN ON"}[mode]
        color = FAN_COLORS[mode]
        self.lprof.setText(mode_text)
        self.lprof.setStyleSheet(f"""
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 #1a2230, stop:1 #141b26);
            border: 2px solid {color};
            border-radius: 14px;
            font-weight:600; font-size:13pt; color:{color};
            padding: 10px;
        """)

        self.title_mode.setText(mode.upper())
        self.title_mode.setStyleSheet(f"""
            font-size:8pt; font-weight:bold; color:{color};
            padding: 2px 8px; background:rgba({int(color[1:3],16)},{int(color[3:5],16)},{int(color[5:7],16)},0.15);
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
    app = QApplication(sys.argv)
    app.setFont(QFont("Segoe UI", 9))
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

    balanced_action = QAction("Balanced", menu)
    balanced_action.setCheckable(True)
    balanced_action.setIcon(icon(FAN_COLORS["balanced"], 32))
    mode_group.addAction(balanced_action)
    balanced_action.triggered.connect(lambda _: set_fan_mode("balanced"))
    menu.addAction(balanced_action)

    max_action = QAction("Max", menu)
    max_action.setCheckable(True)
    max_action.setIcon(icon(FAN_COLORS["max"], 32))
    mode_group.addAction(max_action)
    max_action.triggered.connect(lambda _: set_fan_mode("max"))
    menu.addAction(max_action)

    menu.addSeparator()
    show = QAction("Open Zen Control", menu)
    show.setIcon(icon("#8be08a", 32))
    show.triggered.connect(lambda: (win.show(), win.raise_()))
    menu.addAction(show)
    exit_ = QAction("Exit", menu)
    exit_.triggered.connect(app.quit)
    menu.addAction(exit_)

    tray.setContextMenu(menu)

    def set_fan_mode(mode):
        auto_action.blockSignals(True)
        balanced_action.blockSignals(True)
        max_action.blockSignals(True)
        auto_action.setChecked(mode == "auto")
        balanced_action.setChecked(mode == "balanced")
        max_action.setChecked(mode == "max")
        auto_action.blockSignals(False)
        balanced_action.blockSignals(False)
        max_action.blockSignals(False)

        for m, btn in win.mode_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(m == mode)
            btn.blockSignals(False)

        if mode == "auto":
            ipc_max(False)
            ipc_balanced(False)
        elif mode == "balanced":
            ipc_max(False)
            ipc_balanced(True)
        elif mode == "max":
            ipc_max(True)
            ipc_balanced(False)

    def poll():
        t = temps()
        f = fans()
        state = ipc("status")
        max_on = bool(state.get("max", False))
        balanced_on = bool(state.get("balanced", False))
        if max_on:
            mode = "max"
        elif balanced_on:
            mode = "balanced"
        else:
            mode = "auto"
        win.refresh(t, f, mode)
        auto_action.blockSignals(True)
        balanced_action.blockSignals(True)
        max_action.blockSignals(True)
        auto_action.setChecked(mode == "auto")
        balanced_action.setChecked(mode == "balanced")
        max_action.setChecked(mode == "max")
        auto_action.blockSignals(False)
        balanced_action.blockSignals(False)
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
