"""Library pages: message templates and queries (ordered collections of messages)."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .. import db
from ..config import PLACEHOLDERS
from .widgets import Bus, Card, MessagePreview, button, combo_box, hline, muted

# Telethon's markdown parse mode supports exactly these.
FORMATS = [
    ("B", "**", "**", "Bold  (Ctrl+B)"),
    ("I", "__", "__", "Italic  (Ctrl+I)"),
    ("S", "~~", "~~", "Strikethrough  (Ctrl+Shift+X)"),
    ("<>", "`", "`", "Inline code"),
    ("{ }", "```", "```", "Code block"),
]

MEDIA_FILTER = (
    "Media and documents (*.png *.jpg *.jpeg *.webp *.gif *.bmp "
    "*.mp4 *.mov *.mkv *.avi *.webm *.mp3 *.ogg *.m4a "
    "*.pdf *.txt *.csv *.json *.zip *.doc *.docx *.xls *.xlsx *.ppt *.pptx);;"
    "All files (*.*)"
)
PHOTO_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm"}


def media_kind_for(path: str) -> str:
    suffix = Path(path).suffix.lower()
    if suffix in PHOTO_EXT:
        return "photo"
    if suffix in VIDEO_EXT:
        return "video"
    return "document"


class MessagesPage(QWidget):
    def __init__(self, bus: Bus, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.bus = bus
        self.current_id: int | None = None
        self.media_path = ""
        self.media_kind = ""
        self._build()
        self.reload()

    # -------------------------------------------------- layout
    def _build(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split)

        left = Card("Message templates", "the building blocks")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search messages…")
        self.search.textChanged.connect(self.reload)
        left.body.addWidget(self.search)
        row = QHBoxLayout()
        new_btn = button("New", "primary")
        new_btn.clicked.connect(self._new)
        dup_btn = button("Duplicate")
        dup_btn.clicked.connect(self._duplicate)
        del_btn = button("Delete", "danger")
        del_btn.clicked.connect(self._delete)
        row.addWidget(new_btn)
        row.addWidget(dup_btn)
        row.addStretch(1)
        row.addWidget(del_btn)
        left.body.addLayout(row)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._on_select)
        left.body.addWidget(self.list, 1)
        split.addWidget(left)

        right = Card("Editor", "markdown, buttons, attachments")
        save_btn = button("Save message", "primary")
        save_btn.setToolTip("Ctrl+S")
        save_btn.clicked.connect(self._save)
        if right.header is not None:
            right.header.addWidget(save_btn)
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Internal name, e.g. “Fishing reason 1”")
        right.body.addWidget(self.title_edit)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(4)
        for text, prefix, suffix, tip in FORMATS:
            fmt = button(text, "")
            fmt.setObjectName("Format")
            fmt.setToolTip(tip)
            fmt.setCursor(Qt.CursorShape.PointingHandCursor)
            fmt.clicked.connect(lambda _=False, p=prefix, s=suffix: self._wrap(p, s))
            toolbar.addWidget(fmt)
        link_btn = button("🔗 Link", "ghost", "Wrap the selection in a markdown link")
        link_btn.clicked.connect(self._wrap_link)
        toolbar.addWidget(link_btn)
        clear_btn = button("Clear format", "ghost", "Strip markdown characters")
        clear_btn.clicked.connect(self._strip_format)
        toolbar.addWidget(clear_btn)
        toolbar.addStretch(1)
        right.body.addLayout(toolbar)

        self.body_edit = QPlainTextEdit()
        self.body_edit.setPlaceholderText(
            "Message text.\n\nSelect text and use the buttons above, or type markdown: "
            "**bold**, __italic__, ~~strike~~, `code`, [click here](https://example.com)."
        )
        self.body_edit.setMinimumHeight(140)
        self.body_edit.textChanged.connect(self._update_preview)
        right.body.addWidget(self.body_edit, 1)

        placeholders = QHBoxLayout()
        self.placeholder_combo = combo_box()
        self.placeholder_combo.addItem("Insert placeholder…", "")
        for token in PLACEHOLDERS:
            self.placeholder_combo.addItem(token, token)
        self.placeholder_combo.currentIndexChanged.connect(self._insert_placeholder)
        placeholders.addWidget(self.placeholder_combo)
        placeholders.addStretch(1)
        right.body.addLayout(placeholders)

        media_row = QHBoxLayout()
        attach_btn = button("Attach photo, video or file…")
        attach_btn.clicked.connect(self._attach_file)
        self.media_label = muted("No attachment")
        remove_media_btn = button("Remove", "ghost")
        remove_media_btn.clicked.connect(self._clear_media)
        media_row.addWidget(attach_btn)
        media_row.addWidget(self.media_label, 1)
        media_row.addWidget(remove_media_btn)
        right.body.addLayout(media_row)

        right.body.addWidget(hline())
        right.body.addWidget(muted(
            "Note: inline buttons only render for bots. Telegram drops them on "
            "messages sent from a user account, so links belong in the text instead."
        ))

        right.body.addWidget(muted("Preview"))
        self.preview = MessagePreview()
        self.preview.setMinimumHeight(150)
        right.body.addWidget(self.preview)

        split.addWidget(right)

        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)

        QShortcut(QKeySequence("Ctrl+B"), self.body_edit, activated=lambda: self._wrap("**", "**"))
        QShortcut(QKeySequence("Ctrl+I"), self.body_edit, activated=lambda: self._wrap("__", "__"))
        QShortcut(QKeySequence("Ctrl+Shift+X"), self.body_edit, activated=lambda: self._wrap("~~", "~~"))
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save)

    # -------------------------------------------------- data
    def reload(self) -> None:
        keep = self.current_id
        self.list.blockSignals(True)
        self.list.clear()
        for row in db.list_messages(self.search.text().strip()):
            title = row["title"] or (row["body"].splitlines()[0] if row["body"] else "untitled")
            if row["media_path"]:
                title = f"📎 {title}"
            item = QListWidgetItem(title[:70])
            item.setData(Qt.ItemDataRole.UserRole, row["id"])
            self.list.addItem(item)
        self.list.blockSignals(False)

        for index in range(self.list.count()):
            if self.list.item(index).data(Qt.ItemDataRole.UserRole) == keep:
                self.list.setCurrentRow(index)
                return
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            self.current_id = None
            self._clear_editor()

    def _on_select(self, index: int) -> None:
        if index < 0:
            return
        message_id = self.list.item(index).data(Qt.ItemDataRole.UserRole)
        row = db.get_message(int(message_id))
        if row is None:
            return
        self.current_id = int(row["id"])
        self.title_edit.setText(row["title"])
        self.body_edit.setPlainText(row["body"])
        self.media_path = row["media_path"] or ""
        self.media_kind = row["media_kind"] or ""
        self._refresh_media_label()
        self._update_preview()

    def _clear_editor(self) -> None:
        self.title_edit.clear()
        self.body_edit.clear()
        self.media_path = ""
        self.media_kind = ""
        self._refresh_media_label()
        self._update_preview()


    # -------------------------------------------------- formatting
    def _wrap(self, prefix: str, suffix: str) -> None:
        cursor = self.body_edit.textCursor()
        if cursor.hasSelection():
            cursor.insertText(f"{prefix}{cursor.selectedText()}{suffix}")
        else:
            cursor.insertText(prefix + suffix)
            cursor.setPosition(cursor.position() - len(suffix))
            self.body_edit.setTextCursor(cursor)
        self.body_edit.setFocus()

    def _strip_format(self) -> None:
        text = self.body_edit.toPlainText()
        for token in ("**", "__", "~~", "```", "`"):
            text = text.replace(token, "")
        self.body_edit.setPlainText(text)

    def _insert_placeholder(self, index: int) -> None:
        token = self.placeholder_combo.itemData(index)
        if token:
            self.body_edit.insertPlainText(token)
            self.placeholder_combo.setCurrentIndex(0)

    def _wrap_link(self) -> None:
        cursor = self.body_edit.textCursor()
        selected = cursor.selectedText().strip()
        if not selected:
            QMessageBox.information(self, "Select text first",
                                    "Highlight the words you want to turn into a link.")
            return
        url, ok = QInputDialog.getText(self, "Link URL", "Where should it point?")
        if not ok or not url.strip():
            return
        cursor.insertText(f"[{selected}]({url.strip()})")

    # -------------------------------------------------- media
    def _attach_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Attach a file", "", MEDIA_FILTER)
        if not path:
            return
        self.media_path = path
        self.media_kind = media_kind_for(path)
        self._refresh_media_label()
        self._update_preview()

    def _clear_media(self) -> None:
        self.media_path = ""
        self.media_kind = ""
        self._refresh_media_label()
        self._update_preview()

    def _refresh_media_label(self) -> None:
        if not self.media_path:
            self.media_label.setText("No attachment")
            return
        name = Path(self.media_path).name
        size = Path(self.media_path).stat().st_size if Path(self.media_path).is_file() else 0
        self.media_label.setText(f"{self.media_kind}: {name} ({size / 1024:.0f} KB)")


    # -------------------------------------------------- preview
    def _update_preview(self) -> None:
        self.preview.set_message(
            self.body_edit.toPlainText(),
            self.media_path,
            self.media_kind,
        )

    # -------------------------------------------------- actions
    def _new(self) -> None:
        self.list.clearSelection()
        self.current_id = None
        self._clear_editor()
        self.title_edit.setFocus()

    def _duplicate(self) -> None:
        if self.current_id is None:
            return
        row = db.get_message(self.current_id)
        if row is None:
            return
        self.current_id = db.add_message(
            f"{row['title']} (copy)", row["body"], "[]",
            row["media_path"], row["media_kind"],
        )
        self.reload()
        self.bus.messages_changed.emit()

    def _delete(self) -> None:
        if self.current_id is None:
            return
        if QMessageBox.question(self, "Delete message",
                                "Delete this template? Queries using it will lose it too."
                                ) != QMessageBox.StandardButton.Yes:
            return
        db.delete_message(self.current_id)
        self.current_id = None
        self.reload()
        self.bus.messages_changed.emit()
        self.bus.queries_changed.emit()

    def _save(self) -> None:
        body = self.body_edit.toPlainText().strip()
        if not body and not self.media_path:
            QMessageBox.warning(self, "Nothing to save", "Write some text or attach a file first.")
            return
        if self.media_path and not Path(self.media_path).is_file():
            QMessageBox.warning(self, "File missing",
                                f"{Path(self.media_path).name} is no longer on disk.")
            return
        title = self.title_edit.text().strip() or (body.splitlines()[0][:48] if body else "attachment")
        if self.current_id is None:
            self.current_id = db.add_message(title, body, "[]", self.media_path, self.media_kind)
        else:
            db.update_message(self.current_id, title, body, "[]", self.media_path, self.media_kind)
        self.reload()
        self.bus.messages_changed.emit()


class QueriesPage(QWidget):
    def __init__(self, bus: Bus, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.bus = bus
        self.qid: int | None = None
        self._build()
        self.reload()
        bus.messages_changed.connect(self._reload_library)

    # -------------------------------------------------- layout
    def _build(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split)

        left = Card("Queries", "one query = one send campaign")
        self.query_list = QListWidget()
        self.query_list.currentRowChanged.connect(self._on_query_select)
        left.body.addWidget(self.query_list, 1)
        row = QHBoxLayout()
        new_btn = button("New query", "primary")
        new_btn.clicked.connect(self._new_query)
        del_btn = button("Delete", "danger")
        del_btn.clicked.connect(self._delete_query)
        row.addWidget(new_btn)
        row.addStretch(1)
        row.addWidget(del_btn)
        left.body.addLayout(row)
        split.addWidget(left)

        middle = QWidget()
        middle_layout = QVBoxLayout(middle)
        middle_layout.setContentsMargins(0, 0, 0, 0)
        middle_layout.setSpacing(12)

        settings = Card("Query settings")
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Query name")
        self.desc_edit = QLineEdit()
        self.desc_edit.setPlaceholderText("Description (optional)")
        settings.body.addWidget(self.name_edit)
        settings.body.addWidget(self.desc_edit)

        gap_row = QHBoxLayout()
        gap_row.addWidget(muted("Delay between messages"))
        self.gap_min = QDoubleSpinBox()
        self.gap_max = QDoubleSpinBox()
        for box in (self.gap_min, self.gap_max):
            box.setRange(0.0, 3600.0)
            box.setDecimals(1)
            box.setSingleStep(1.0)
            box.setSuffix(" s")
        self.gap_min.setValue(6)
        self.gap_max.setValue(18)
        gap_row.addWidget(self.gap_min)
        gap_row.addWidget(muted("to"))
        gap_row.addWidget(self.gap_max)
        gap_row.addStretch(1)
        settings.body.addLayout(gap_row)

        self.typing_check = QCheckBox("Show a typing indicator before each message")
        self.typing_check.setChecked(True)
        settings.body.addWidget(self.typing_check)

        save_row = QHBoxLayout()
        save_row.addStretch(1)
        save_btn = button("Save query", "primary")
        save_btn.clicked.connect(self._save_query)
        save_row.addWidget(save_btn)
        settings.body.addLayout(save_row)
        middle_layout.addWidget(settings)

        library = Card("Add from message library")
        self.library_list = QListWidget()
        library.body.addWidget(self.library_list, 1)
        add_row = QHBoxLayout()
        add_row.addStretch(1)
        add_btn = button("Add to query →", "primary")
        add_btn.clicked.connect(self._add_item)
        add_row.addWidget(add_btn)
        library.body.addLayout(add_row)
        middle_layout.addWidget(library, 1)
        split.addWidget(middle)

        right = Card("Messages in this query", "sent in this order")
        self.item_list = QListWidget()
        right.body.addWidget(self.item_list, 1)
        order_row = QHBoxLayout()
        up_btn = button("↑ Up", "ghost")
        up_btn.clicked.connect(lambda: self._move(-1))
        down_btn = button("↓ Down", "ghost")
        down_btn.clicked.connect(lambda: self._move(1))
        remove_btn = button("Remove", "danger")
        remove_btn.clicked.connect(self._remove_item)
        order_row.addWidget(up_btn)
        order_row.addWidget(down_btn)
        order_row.addStretch(1)
        order_row.addWidget(remove_btn)
        right.body.addLayout(order_row)
        self.estimate = muted("No query selected.")
        right.body.addWidget(self.estimate)
        preview_btn = button("Preview sequence")
        preview_btn.clicked.connect(self._preview)
        right.body.addWidget(preview_btn)
        split.addWidget(right)

        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        split.setStretchFactor(2, 3)

    # -------------------------------------------------- data
    def reload(self) -> None:
        keep = self.qid
        self.query_list.blockSignals(True)
        self.query_list.clear()
        for row in db.list_queries():
            item = QListWidgetItem(f"{row['name']}  ·  {row['items']} msg")
            item.setData(Qt.ItemDataRole.UserRole, row["id"])
            self.query_list.addItem(item)
        self.query_list.blockSignals(False)
        self._reload_library()

        for index in range(self.query_list.count()):
            if self.query_list.item(index).data(Qt.ItemDataRole.UserRole) == keep:
                self.query_list.setCurrentRow(index)
                return
        if self.query_list.count():
            self.query_list.setCurrentRow(0)
        else:
            self.qid = None
            self._reload_items()

    def _reload_library(self) -> None:
        self.library_list.clear()
        for row in db.list_messages():
            title = row["title"] or row["body"][:40]
            if row["media_path"]:
                title = f"📎 {title}"
            item = QListWidgetItem(title[:70])
            item.setData(Qt.ItemDataRole.UserRole, row["id"])
            self.library_list.addItem(item)

    def _on_query_select(self, index: int) -> None:
        if index < 0:
            return
        qid = int(self.query_list.item(index).data(Qt.ItemDataRole.UserRole))
        row = db.get_query(qid)
        if row is None:
            return
        self.qid = qid
        self.name_edit.setText(row["name"])
        self.desc_edit.setText(row["description"])
        self.gap_min.setValue(float(row["gap_min"]))
        self.gap_max.setValue(float(row["gap_max"]))
        self.typing_check.setChecked(bool(row["typing"]))
        self._reload_items()

    def _reload_items(self) -> None:
        self.item_list.clear()
        if self.qid is None:
            self.estimate.setText("No query selected.")
            return
        rows = db.query_items(self.qid)
        for row in rows:
            prefix = "📎 " if row["media_path"] else ""
            item = QListWidgetItem(prefix + (row["title"] or row["body"][:40]))
            item.setData(Qt.ItemDataRole.UserRole, row["item_id"])
            self.item_list.addItem(item)
        if not rows:
            self.estimate.setText("Empty query — add messages from the library.")
            return
        avg_gap = (self.gap_min.value() + self.gap_max.value()) / 2
        total = len(rows) * (avg_gap + (3 if self.typing_check.isChecked() else 0))
        self.estimate.setText(
            f"{len(rows)} messages · about {int(total // 60)}m {int(total % 60)}s per person"
        )

    # -------------------------------------------------- actions
    def _new_query(self) -> None:
        name, ok = QInputDialog.getText(self, "New query", "Query name:")
        if not ok or not name.strip():
            return
        try:
            self.qid = db.add_query(name.strip())
        except Exception:
            QMessageBox.warning(self, "Name taken", "A query with that name already exists.")
            return
        self.reload()
        self.bus.queries_changed.emit()

    def _delete_query(self) -> None:
        if self.qid is None:
            return
        if QMessageBox.question(self, "Delete query", "Delete this query and its message order?"
                                ) != QMessageBox.StandardButton.Yes:
            return
        db.delete_query(self.qid)
        self.qid = None
        self.reload()
        self.bus.queries_changed.emit()

    def _save_query(self) -> None:
        if self.qid is None:
            QMessageBox.information(self, "No query", "Create a query first.")
            return
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "Name required", "Give the query a name.")
            return
        low, high = self.gap_min.value(), self.gap_max.value()
        if high < low:
            high = low
        db.update_query(
            self.qid,
            self.name_edit.text().strip(),
            self.desc_edit.text().strip(),
            low,
            high,
            1 if self.typing_check.isChecked() else 0,
        )
        self.reload()
        self.bus.queries_changed.emit()

    def _add_item(self) -> None:
        if self.qid is None:
            QMessageBox.information(self, "No query", "Create a query first.")
            return
        item = self.library_list.currentItem()
        if item is None:
            return
        message_id = int(item.data(Qt.ItemDataRole.UserRole))
        if not db.add_query_item(self.qid, message_id):
            QMessageBox.information(self, "Already added", "That message is already in this query.")
            return
        self._reload_items()
        self.bus.queries_changed.emit()

    def _remove_item(self) -> None:
        item = self.item_list.currentItem()
        if item is None:
            return
        db.remove_query_item(int(item.data(Qt.ItemDataRole.UserRole)))
        self._reload_items()
        self.bus.queries_changed.emit()

    def _move(self, delta: int) -> None:
        item = self.item_list.currentItem()
        if item is None:
            return
        row = self.item_list.currentRow()
        db.move_query_item(int(item.data(Qt.ItemDataRole.UserRole)), delta)
        self._reload_items()
        self.item_list.setCurrentRow(max(0, min(self.item_list.count() - 1, row + delta)))
        self.bus.queries_changed.emit()

    def _preview(self) -> None:
        if self.qid is None:
            return
        rows = db.query_items(self.qid)
        if not rows:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Sequence preview")
        dialog.resize(640, 560)
        layout = QVBoxLayout(dialog)
        stack = QWidget()
        stack_layout = QVBoxLayout(stack)
        stack_layout.setContentsMargins(0, 0, 0, 0)
        stack_layout.setSpacing(14)
        for index, row in enumerate(rows, 1):
            header = muted(f"{index}. {row['title']}")
            stack_layout.addWidget(header)
            bubble = MessagePreview()
            bubble.set_message(row["body"], row["media_path"], row["media_kind"])
            stack_layout.addWidget(bubble)
        stack_layout.addStretch(1)
        from PyQt6.QtWidgets import QScrollArea  # local import keeps the top tidy
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(stack)
        layout.addWidget(scroll)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec()
