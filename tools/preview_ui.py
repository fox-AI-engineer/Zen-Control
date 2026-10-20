#!/usr/bin/env python3
"""Render the dashboard with sample readings, without contacting the daemon.

QT_QPA_PLATFORM=offscreen python3 tools/preview_ui.py /tmp/zen-ui.png
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "usr_local_bin"))
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QAction, QMenu
from zenctl import Window, FAN_COLORS, MENU_STYLE, icon


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--width", type=int, default=460)
    parser.add_argument("--height", type=int, default=560)
    args = parser.parse_args()
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    app = QApplication([])
    window = Window()
    window.resize(args.width, args.height)
    window.refresh({"cpu": 64, "gpu": 58},
                   {"fan1_input": 3670, "fan2_input": 3210}, "auto")
    for gauge in (window.gauge_cpu, window.gauge_gpu):
        gauge.animatedValue = gauge.value
    window.show()
    app.processEvents()
    assert window.grab().save(str(args.output)), "Could not save dashboard preview"
    menu = QMenu()
    menu.setStyleSheet(MENU_STYLE)
    heading = menu.addAction("ZEN CONTROL")
    heading.setEnabled(False)
    menu.addSeparator()
    for mode in ("auto", "quiet", "max"):
        action = QAction(icon(FAN_COLORS[mode], 32), mode.title(), menu)
        action.setCheckable(True)
        action.setChecked(mode == "auto")
        menu.addAction(action)
    menu.addSeparator()
    menu.addAction("Open Zen Control")
    menu.addAction("Exit")
    menu.ensurePolished()
    menu.resize(menu.sizeHint())
    assert menu.grab().save(str(args.output.with_name(args.output.stem + "-menu.png")))
    print(f"Rendered {window.width()}x{window.height()} to {args.output}")


if __name__ == "__main__":
    main()
