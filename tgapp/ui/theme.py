"""Modern dark palette and stylesheet (Qt Style Sheets only, no external deps)."""

from __future__ import annotations

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication

BG = "#0e1116"
SURFACE = "#161b23"
SURFACE_2 = "#1c222c"
BORDER = "#262e3b"
TEXT = "#e7ebf2"
MUTED = "#8a94a7"
ACCENT = "#5b8cff"
OK = "#3fb950"
DANGER = "#f2555a"
WARN = "#d9a521"

STYLESHEET = f"""
QWidget {{
    background: transparent;
    color: {TEXT};
    font-size: 13px;
}}
QMainWindow, #Root {{ background: {BG}; }}

/* ---------------- sidebar ---------------- */
#Sidebar {{ background: #11161d; border-right: 1px solid {BORDER}; }}
#Brand {{ color: {TEXT}; font-size: 15px; font-weight: 700; padding: 2px 4px; }}
#BrandSub {{ color: {MUTED}; font-size: 11px; padding: 0 4px 6px 4px; }}
QListWidget#Nav {{
    background: transparent; border: 0; outline: 0; padding: 4px;
}}
QListWidget#Nav::item {{
    color: {MUTED}; padding: 10px 12px; margin: 2px 4px;
    border-radius: 9px; border: 1px solid transparent;
}}
QListWidget#Nav::item:hover {{ background: #1a212b; color: {TEXT}; }}
QListWidget#Nav::item:selected {{
    background: #1d2740; color: {TEXT}; border: 1px solid #2b3f66; font-weight: 600;
}}

/* ---------------- header ---------------- */
#Header {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
#PageTitle {{ font-size: 19px; font-weight: 700; }}
#PageHint {{ color: {MUTED}; font-size: 12px; }}

/* ---------------- cards ---------------- */
#Card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
QLabel#H2 {{ font-size: 14px; font-weight: 700; }}
QLabel#H1 {{ font-size: 19px; font-weight: 700; }}
QLabel#Muted {{ color: {MUTED}; }}
QLabel#Mono {{ font-family: "Cascadia Mono","Consolas",monospace; color: {MUTED}; }}

/* ---------------- pill ---------------- */
QLabel#Pill {{
    background: #1b2230; border: 1px solid #2a3341; border-radius: 10px;
    padding: 3px 10px; color: {MUTED}; font-size: 12px;
}}
QLabel#Pill[state="ready"] {{ color: {OK}; border-color: #1e3a26; background: #12241a; }}
QLabel#Pill[state="connecting"] {{ color: {WARN}; border-color: #3b3218; background: #241f10; }}
QLabel#Pill[state="unauthorized"] {{ color: {DANGER}; border-color: #4a2326; background: #241416; }}

/* ---------------- buttons ---------------- */
QPushButton {{
    background: {SURFACE_2}; border: 1px solid #2c3542; border-radius: 8px;
    padding: 7px 14px; color: {TEXT};
}}
QPushButton:hover {{ background: #232b37; border-color: #37414f; }}
QPushButton:pressed {{ background: #1a212b; }}
QPushButton:disabled {{ color: #5c6472; background: #151a22; border-color: #212832; }}
QPushButton[variant="primary"] {{
    background: {ACCENT}; border-color: {ACCENT}; color: #0b1020; font-weight: 700;
}}
QPushButton[variant="primary"]:hover {{ background: #7aa2ff; border-color: #7aa2ff; }}
QPushButton[variant="primary"]:disabled {{ background: #2a3f66; border-color: #2a3f66; color: #6b7a94; }}
QPushButton[variant="danger"] {{
    background: transparent; border-color: #5a2a2e; color: {DANGER};
}}
QPushButton[variant="danger"]:hover {{ background: #2a1a1d; }}
QPushButton[variant="ghost"] {{
    background: transparent; border-color: transparent; color: {MUTED}; padding: 5px 8px;
}}
QPushButton[variant="ghost"]:hover {{ background: #1a212b; color: {TEXT}; }}

/* ---------------- inputs ---------------- */
QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: #0f141b; border: 1px solid #2a3341; border-radius: 8px;
    padding: 7px 10px; color: {TEXT};
    selection-background-color: {ACCENT}; selection-color: #0b1020;
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QTextBrowser:focus,
QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {ACCENT}; }}
QLineEdit:disabled, QPlainTextEdit:disabled {{ color: #5c6472; }}
QComboBox::drop-down {{ border: 0; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE}; border: 1px solid #2a3341; border-radius: 8px;
    selection-background-color: #243043; color: {TEXT}; outline: 0;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {{ width: 16px; background: #1c222c; border: 0; }}

/* ---------------- lists / tables ---------------- */
QListWidget, QTableWidget, QTreeWidget {{
    background: #12171f; border: 1px solid #242c38; border-radius: 10px;
    alternate-background-color: #141a23; outline: 0;
}}
QListWidget::item {{ padding: 7px 8px; border-radius: 6px; }}
QListWidget::item:hover {{ background: #182030; }}
QListWidget::item:selected {{ background: #1f2b40; color: {TEXT}; }}
QTableWidget::item {{ padding: 5px; }}
QTableWidget::item:selected {{ background: #1f2b40; color: {TEXT}; }}
QHeaderView::section {{
    background: #151b24; color: {MUTED}; border: 0; border-bottom: 1px solid #242c38;
    padding: 8px; font-weight: 600;
}}
QTableCornerButton::section {{ background: #151b24; border: 0; }}

/* ---------------- misc ---------------- */
QProgressBar {{
    background: #12171f; border: 1px solid #242c38; border-radius: 7px;
    height: 8px; text-align: center; color: {MUTED}; font-size: 11px;
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 6px; }}
QCheckBox {{ spacing: 8px; color: {TEXT}; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border-radius: 5px;
    border: 1px solid #38424f; background: #0f141b;
}}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QSplitter::handle {{ background: transparent; }}
QPlainTextEdit#Log {{
    background: #0b0f14; border: 1px solid #1d242e; border-radius: 10px;
    font-family: "Cascadia Mono","Consolas",monospace; font-size: 12px;
    color: #c4ccda; padding: 8px;
}}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2c3542; border-radius: 5px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: #3a4554; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #2c3542; border-radius: 5px; min-width: 28px; }}
QScrollArea {{ background: transparent; border: 0; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollArea > QWidget > QScrollBar {{ background: transparent; }}
QPushButton#InlineButton {{
    background: #1b2331; border: 1px solid #2b3f66; border-radius: 8px;
    color: #7aa2ff; padding: 7px 10px;
}}
QPushButton#InlineButton:hover {{ background: #22304a; border-color: #3d5c94; }}
QPushButton#Format {{
    background: #1c222c; border: 1px solid #2c3542; border-radius: 7px;
    padding: 3px 8px; font-weight: 700; color: #cfd6e2; min-width: 24px;
}}
QPushButton#Format:hover {{ background: #26303d; color: #ffffff; }}
QToolTip {{
    background: {SURFACE_2}; color: {TEXT}; border: 1px solid #38424f;
    border-radius: 6px; padding: 5px 8px;
}}
QStatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; color: {MUTED}; }}
"""


def apply(app: QApplication) -> None:
    families = set(QFontDatabase.families())
    for name in ("Segoe UI Variable Text", "Segoe UI", "Inter", "Noto Sans"):
        if name in families:
            app.setFont(QFont(name, 10))
            break
    app.setStyleSheet(STYLESHEET)
