"""Small shared widgets: card container, nav list, log view, event bus."""

from __future__ import annotations

import html as html_mod
import re
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)


class Bus(QObject):
    """Cross-page notifications so tabs stay in sync without knowing each other."""

    messages_changed = pyqtSignal()
    queries_changed = pyqtSignal()
    targets_changed = pyqtSignal()
    groups_changed = pyqtSignal()
    session_changed = pyqtSignal()


class Card(QFrame):
    """Rounded panel with optional title and a body layout to add widgets to."""

    def __init__(self, title: str = "", hint: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)

        self.header = None
        if title:
            header = QHBoxLayout()
            header.setSpacing(8)
            label = QLabel(title)
            label.setObjectName("H2")
            header.addWidget(label)
            header.addStretch(1)
            if hint:
                hint_label = QLabel(hint)
                hint_label.setObjectName("Muted")
                hint_label.setWordWrap(True)
                header.addWidget(hint_label)
            self.header = header
            outer.addLayout(header)

        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        outer.addLayout(self.body, 1)


class NavList(QListWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Nav")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)


class Pill(QLabel):
    """Status chip that recolours itself for ready/connecting/unauthorized."""

    def __init__(self, text: str = "offline", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("Pill")
        self.set_state("disconnected", text)

    def set_state(self, state: str, text: str | None = None) -> None:
        self.setProperty("state", state)
        if text is not None:
            self.setText(text)
        self.style().unpolish(self)
        self.style().polish(self)


class LogView(QPlainTextEdit):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Log")
        self.setReadOnly(True)
        self.setMaximumBlockCount(2000)

    def _append(self, text: str, color: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        safe = html_mod.escape(text)
        self.appendHtml(
            f'<span style="color:#5c6472">{stamp}</span> '
            f'<span style="color:{color}">{safe}</span>'
        )

    def info(self, text: str) -> None:
        self._append(text, "#8a94a7")

    def good(self, text: str) -> None:
        self._append(text, "#3fb950")

    def warn(self, text: str) -> None:
        self._append(text, "#d9a521")

    def bad(self, text: str) -> None:
        self._append(text, "#f2555a")


def human_size(path: str | Path) -> str:
    try:
        size = Path(path).stat().st_size
    except OSError:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


class MessagePreview(QFrame):
    """Chat-bubble style preview: media, formatted text, then inline buttons."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.media = QLabel()
        self.media.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.media.hide()
        layout.addWidget(self.media)

        self.body = QTextBrowser()
        self.body.setOpenExternalLinks(True)
        self.body.setMinimumHeight(80)
        layout.addWidget(self.body)

        layout.addStretch(1)

    def set_message(self, text: str, media_path: str = "",
                    media_kind: str = "") -> None:
        self.media.hide()
        self.media.setStyleSheet("")
        self.media.clear()
        if media_path:
            path = Path(media_path)
            if path.is_file():
                if (media_kind or "document") == "photo":
                    pixmap = QPixmap(str(path))
                    if not pixmap.isNull():
                        pixmap = pixmap.scaled(
                            440, 260,
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation,
                        )
                        self.media.setPixmap(pixmap)
                        self.media.show()
                    else:
                        self.media.setText(f"photo  ·  {path.name}  ·  {human_size(path)}")
                        self.media.show()
                else:
                    icon = "▶" if media_kind == "video" else "📄"
                    self.media.setText(f"{icon}  {path.name}  ·  {human_size(path)}")
                    self.media.setStyleSheet(
                        "color:#8a94a7; background:#0f141b; border:1px solid #242c38;"
                        "border-radius:8px; padding:10px;"
                    )
                    self.media.show()
            else:
                self.media.setText(f"missing file: {path.name}")
                self.media.setStyleSheet("color:#f2555a;")
                self.media.show()

        if text.strip():
            self.body.setHtml(
                f'<div style="color:#e7ebf2; font-size:13px">{md_to_html(text)}</div>'
            )
        else:
            self.body.setHtml('<div style="color:#5c6472">(no text)</div>')



class PageScroll(QScrollArea):
    """Wrap a page so a narrow window scrolls instead of hiding its right edge."""

    def __init__(self, inner: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setWidget(inner)


def hline() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setStyleSheet("color:#242c38; background:#242c38; max-height:1px;")
    return line


def button(text: str, variant: str = "", tooltip: str = "") -> QPushButton:
    btn = QPushButton(text)
    if variant:
        btn.setProperty("variant", variant)
    if tooltip:
        btn.setToolTip(tooltip)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


def label(text: str, name: str = "") -> QLabel:
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    return lbl


def muted(text: str) -> QLabel:
    lbl = label(text, "Muted")
    lbl.setWordWrap(True)
    return lbl


def combo_box() -> QComboBox:
    """Combo that does not grow to fit its longest item (long group names)."""
    box = QComboBox()
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(10)
    return box


def md_to_html(text: str) -> str:
    """Telethon's markdown subset, for the preview: bold, italic, strike, code,
    fenced code blocks and links."""
    chunks = re.split(r"```(.*?)```", text, flags=re.S)
    output = []
    for index, chunk in enumerate(chunks):
        if index % 2 == 1:
            body = html_mod.escape(chunk.strip("\n"))
            output.append(
                '<pre style="background:#0b0f14;border:1px solid #242c38;border-radius:8px;'
                'padding:8px;color:#c4ccda;font-family:Consolas,monospace;white-space:pre-wrap">'
                f"{body}</pre>"
            )
        else:
            output.append(_md_inline(chunk))
    return "".join(output)


def _md_inline(text: str) -> str:
    out = html_mod.escape(text)
    out = re.sub(
        r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)",
        r'<a href="\2" style="color:#5b8cff">\1</a>',
        out,
    )
    out = re.sub(r"~~([^~\n]+)~~", r"<s>\1</s>", out)
    out = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"(?<!\w)__([^_\n]+)__(?!\w)", r"<i>\1</i>", out)
    out = re.sub(
        r"`([^`\n]+)`",
        r'<code style="background:#0f141b;padding:1px 4px;border-radius:4px">\1</code>',
        out,
    )
    return out.replace("\n", "<br>")
