"""People pages, provider-aware: Audience and Discover for every platform."""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import db
from ..providers import PROVIDERS
from .state import AppState
from .widgets import Bus, Card, button, combo_box, muted


class TargetsPage(QWidget):
    def __init__(self, app: AppState, providers: dict, bus: Bus, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app = app
        self.providers = providers
        self.bus = bus
        self._build()
        bus.targets_changed.connect(self.reload)
        bus.groups_changed.connect(self.reload_groups)
        app.provider_changed.connect(self._on_provider)
        self.reload_groups()
        self.reload()

    @property
    def worker(self):
        return self.providers[self.app.provider]

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        card = Card("Audience", "everyone the active platform can message")
        top = QHBoxLayout()
        self.group_filter = combo_box()
        self.group_filter.currentIndexChanged.connect(self.reload)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name, @username, phone or id…")
        self.search.textChanged.connect(self.reload)
        self.add_btn = button("Add by @username", "primary")
        self.add_btn.clicked.connect(self._add_one)
        remove_btn = button("Remove selected", "danger")
        remove_btn.clicked.connect(self._remove_selected)

        top.addWidget(QLabel("Group:"))
        top.addWidget(self.group_filter, 1)
        top.addWidget(self.search, 2)
        top.addWidget(self.add_btn)
        top.addWidget(remove_btn)
        card.body.addLayout(top)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Name", "Handle", "ID / Phone", "Groups", "Added"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        card.body.addWidget(self.table, 1)

        self.count_label = muted("0 people")
        card.body.addWidget(self.count_label)
        root.addWidget(card, 1)

    def _on_provider(self, provider: str) -> None:
        info = PROVIDERS[provider]
        label = {"telegram": "Add by @username", "discord": "Add by user ID",
                 "whatsapp": "Add by phone number", "instagram": "Add by @username"}
        self.add_btn.setText(label.get(provider, "Add recipient"))
        self.reload_groups()
        self.reload()

    def reload_groups(self) -> None:
        current = self.group_filter.currentData()
        self.group_filter.blockSignals(True)
        self.group_filter.clear()
        self.group_filter.addItem("All groups", None)
        for row in db.list_groups(self.app.provider):
            self.group_filter.addItem(f"{row['title']} ({row['people']})", row["id"])
        self.group_filter.setCurrentIndex(max(0, self.group_filter.findData(current)))
        self.group_filter.blockSignals(False)
        self.reload()

    def reload(self) -> None:
        group_id = self.group_filter.currentData() if self.group_filter.count() else None
        rows = db.list_targets(self.app.provider, group_id, self.search.text().strip())
        self.table.setRowCount(0)
        for row in rows:
            index = self.table.rowCount()
            self.table.insertRow(index)
            name = " ".join(p for p in [row["first_name"], row["last_name"]] if p) or "—"
            handle = f"@{row['username']}" if row["username"] else "—"
            values = [name, handle, str(row["tg_id"]), row["group_names"] or "—", row["added_at"][:10]]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, row["id"])
                self.table.setItem(index, column, item)
        self.count_label.setText(f"{len(rows)} people · {PROVIDERS[self.app.provider]['name']}")

    def _add_one(self) -> None:
        provider = self.app.provider
        prompts = {
            "telegram": ("Add person", "Telegram @username or phone:", "username"),
            "discord": ("Add person", "Discord user ID (snowflake):", "id"),
            "whatsapp": ("Add person", "Phone number, international format:", "phone"),
            "instagram": ("Add person", "Instagram @username:", "username"),
        }
        title, prompt, mode = prompts[provider]
        text, ok = QInputDialog.getText(self, title, prompt)
        if not ok or not text.strip():
            return
        text = text.strip()
        worker = self.worker
        if provider == "telegram":
            worker.resolve_target(text)
            return
        if provider == "discord":
            if not text.isdigit():
                QMessageBox.warning(self, "Bad ID", "A Discord user ID is a long number.")
                return
            db.add_target(int(text), "", f"ID {text}", "", None, None, provider)
        elif provider == "whatsapp":
            phone = "".join(ch for ch in text if ch.isdigit())
            db.add_target(int(phone) if phone.isdigit() else hash(phone), "", phone, "", None, None, provider)
            # first_name carries the phone for rendering {name}
        else:  # instagram: resolve on connect
            worker.target_resolved.connect(
                lambda info: self._resolved(provider, info), Qt.ConnectionType.UniqueConnection
            )
            if not hasattr(worker, "resolve_target"):
                QMessageBox.information(self, "Needs connection", "Connect Instagram first (Sessions).")
                return
            worker.resolve_target(text)
            return
        self.reload()
        self.bus.targets_changed.emit()

    def _resolved(self, provider: str, info: dict) -> None:
        db.add_target(
            info["tg_id"], info["username"], info["first_name"],
            info["last_name"], info.get("access_hash"), None, provider,
        )
        self.reload()
        self.bus.targets_changed.emit()

    def _remove_selected(self) -> None:
        rows = {index.row() for index in self.table.selectedIndexes()}
        if not rows:
            return
        if QMessageBox.question(self, "Remove people", f"Remove {len(rows)} people from the list?"
                                ) != QMessageBox.StandardButton.Yes:
            return
        ids = [int(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)) for row in rows]
        db.delete_targets(ids)
        self.reload()
        self.bus.targets_changed.emit()


class DiscoverPage(QWidget):
    def __init__(self, app: AppState, providers: dict, bus: Bus, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app = app
        self.providers = providers
        self.bus = bus
        self._members: list[dict] = []
        self._current_group: dict | None = None
        self._public: list[dict] = []
        self._build()
        self._wire()
        app.provider_changed.connect(self._on_provider)
        self._on_provider(self.app.provider)

    @property
    def worker(self):
        return self.providers[self.app.provider]

    def _build(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(12)

        self.source = Card("Source", "discovery differs per platform")
        self.source_stack = QStackedWidget()
        self.source.body.addWidget(self.source_stack, 1)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Limit"))
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(10, 10000)
        self.limit_spin.setSingleStep(50)
        self.limit_spin.setValue(int(db.get_setting("member_limit", "500") or 500))
        controls.addWidget(self.limit_spin)
        self.discover_btn = button("Discover members", "primary")
        self.discover_btn.clicked.connect(self._discover)
        controls.addWidget(self.discover_btn)
        self.source.body.addLayout(controls)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.source.body.addWidget(self.progress)
        left_layout.addWidget(self.source, 1)
        split.addWidget(left)

        right = Card("Discovered people", "tick who to keep")
        self.hint = muted("Pick a source on the left, then discover members.")
        right.body.addWidget(self.hint)
        self.member_list = QListWidget()
        right.body.addWidget(self.member_list, 1)

        username_only = QCheckBox("Only people with a @username")
        username_only.toggled.connect(self._apply_filter)
        self.username_only = username_only
        right.body.addWidget(username_only)

        buttons = QHBoxLayout()
        all_btn = button("Select all", "ghost")
        all_btn.clicked.connect(lambda: self._set_all(Qt.CheckState.Checked))
        none_btn = button("Select none", "ghost")
        none_btn.clicked.connect(lambda: self._set_all(Qt.CheckState.Unchecked))
        add_btn = button("Add ticked to audience", "primary")
        add_btn.clicked.connect(self._add_selected)
        buttons.addWidget(all_btn)
        buttons.addWidget(none_btn)
        buttons.addStretch(1)
        buttons.addWidget(add_btn)
        right.body.addLayout(buttons)
        split.addWidget(right)

        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)

        # ---------- per-provider source panels
        # telegram: chats you are in + public search
        tg = QWidget(); tg_layout = QVBoxLayout(tg); tg_layout.setContentsMargins(0, 0, 0, 0)
        load_btn = button("Load my chats", "primary")
        load_btn.clicked.connect(lambda: self.worker.discover_groups())
        tg_layout.addWidget(load_btn)
        self.chat_table = QTableWidget(0, 3)
        self._style_chat_table(self.chat_table, ("Chat", "Type", "Members"))
        self.chat_table.itemSelectionChanged.connect(self._on_chat_selected)
        tg_layout.addWidget(self.chat_table, 1)
        search_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search public chats…")
        self.search_edit.returnPressed.connect(self._search_public)
        search_btn = button("Search", "primary")
        search_btn.clicked.connect(self._search_public)
        join_btn = button("Join selected")
        join_btn.clicked.connect(self._join_selected)
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(search_btn)
        search_row.addWidget(join_btn)
        tg_layout.addLayout(search_row)
        self.public_table = QTableWidget(0, 4)
        self._style_chat_table(self.public_table, ("Chat", "Type", "Members", "Status"))
        tg_layout.addWidget(self.public_table, 1)
        self.source_stack.addWidget(tg)

        # discord: guilds the bot is in
        dc = QWidget(); dc_layout = QVBoxLayout(dc); dc_layout.setContentsMargins(0, 0, 0, 0)
        gload_btn = button("Load bot's servers", "primary")
        gload_btn.clicked.connect(lambda: self.worker.discover_guilds())
        dc_layout.addWidget(gload_btn)
        self.guild_table = QTableWidget(0, 3)
        self._style_chat_table(self.guild_table, ("Server", "Type", "Members"))
        self.guild_table.itemSelectionChanged.connect(self._on_chat_selected)
        dc_layout.addWidget(self.guild_table, 1)
        dc_layout.addWidget(muted(
            "Member lists need the “Server Members” privileged intent enabled for the bot."
        ))
        self.source_stack.addWidget(dc)

        # instagram: followers/following
        ig = QWidget(); ig_layout = QVBoxLayout(ig); ig_layout.setContentsMargins(0, 0, 0, 0)
        cload_btn = button("Load followers / following", "primary")
        cload_btn.clicked.connect(lambda: self.worker.discover_contacts())
        ig_layout.addWidget(cload_btn)
        ig_layout.addWidget(muted(
            "Lists everyone your account follows and everyone who follows you, "
            "tagged by source."
        ))
        ig_layout.addStretch(1)
        self.source_stack.addWidget(ig)

        # whatsapp: nothing to discover
        wa = QWidget(); wa_layout = QVBoxLayout(wa); wa_layout.setContentsMargins(0, 0, 0, 0)
        wa_layout.addWidget(muted(
            "The WhatsApp Cloud API has no contact discovery. Add phone numbers by hand "
            "on the Audience page — recipients must have messaged the business number "
            "first, or Meta requires an approved template."
        ))
        wa_layout.addStretch(1)
        self.source_stack.addWidget(wa)

        # placeholder for 'none'
        self.source_stack.addWidget(QWidget())

    @staticmethod
    def _style_chat_table(table: QTableWidget, headers: tuple) -> None:
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(list(headers))
        table.verticalHeader().setVisible(False)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, len(headers)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)

    # -------------------------------------------------- wiring
    def _wire(self) -> None:
        for provider, worker in self.providers.items():
            if hasattr(worker, "groups_ready"):
                worker.groups_ready.connect(lambda groups, p=provider: self._on_groups(p, groups))
            if hasattr(worker, "public_ready"):
                worker.public_ready.connect(lambda r, p=provider: self._on_public(p, r))
            if hasattr(worker, "joined"):
                worker.joined.connect(lambda info, p=provider: self._on_joined(p, info))
            if hasattr(worker, "guilds_ready"):
                worker.guilds_ready.connect(lambda groups, p=provider: self._on_groups(p, groups))
            if hasattr(worker, "contacts_ready"):
                worker.contacts_ready.connect(lambda contacts, p=provider: self._on_contacts(p, contacts))
            if hasattr(worker, "members_ready"):
                worker.members_ready.connect(lambda payload, p=provider: self._on_members(p, payload))
            if hasattr(worker, "members_progress"):
                worker.members_progress.connect(
                    lambda done, total, p=provider: self._on_progress(p, done, total)
                )

    def _on_provider(self, provider: str) -> None:
        mode = self.worker.DISCOVERY_MODE
        index = {"chats": 0, "guilds": 1, "contacts": 2, "none": 3}.get(mode, 4)
        self.source_stack.setCurrentIndex(index)
        self.discover_btn.setEnabled(mode != "none")
        self.hint.setText(
            "The WhatsApp Cloud API has no discovery — add recipients by phone on the Audience page."
            if mode == "none" else "Pick a source on the left, then discover members."
        )

    # -------------------------------------------------- selection
    def _selected_row(self) -> int:
        table = self._active_table()
        rows = {index.row() for index in table.selectedIndexes()}
        return sorted(rows)[0] if rows else -1

    def _active_table(self) -> QTableWidget:
        return {0: self.chat_table, 1: self.guild_table}.get(self.source_stack.currentIndex(),
                                                            self.chat_table)

    def _on_chat_selected(self) -> None:
        self.discover_btn.setEnabled(self._selected_row() >= 0 and
                                     self.worker.DISCOVERY_MODE != "none")

    def _discover(self) -> None:
        row = self._selected_row()
        if row < 0 or self.worker.DISCOVERY_MODE == "none":
            return
        table = self._active_table()
        info = table.item(row, 0).data(Qt.ItemDataRole.UserRole) or {}
        self._current_group = {
            "tg_id": int(info.get("tg_id")),
            "title": table.item(row, 0).text(),
        }
        self.member_list.clear()
        self._members = []
        self.progress.setRange(0, 0)
        self.hint.setText(f"Reading members of {self._current_group['title']}…")
        self.worker.discover_members(int(self._current_group["tg_id"]), self.limit_spin.value())

    # -------------------------------------------------- telegram extras
    def _search_public(self) -> None:
        if hasattr(self.worker, "search_public"):
            query = self.search_edit.text().strip()
            if query:
                self.worker.search_public(query)

    def _join_selected(self) -> None:
        if not hasattr(self.worker, "join_group"):
            return
        row = self.public_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Nothing selected", "Select a chat to join.")
            return
        info = self.public_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if info and not info.get("joined"):
            self.worker.join_group(int(info["tg_id"]))

    def _on_joined(self, provider: str, info: dict) -> None:
        for row in range(self.public_table.rowCount()):
            entry = self.public_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            if entry and entry["tg_id"] == info["tg_id"]:
                entry["joined"] = True
                self.public_table.setItem(row, 3, QTableWidgetItem("joined"))
        QTimer.singleShot(600, self.worker.discover_groups)

    # -------------------------------------------------- results
    def _on_groups(self, provider: str, groups: list) -> None:
        for group in groups:
            db.upsert_group(group["tg_id"], group["title"], group["kind"],
                            group["members"], provider)
        table = self.chat_table if provider == "telegram" else self.guild_table
        table.setRowCount(0)
        for group in groups:
            index = table.rowCount()
            table.insertRow(index)
            title_item = QTableWidgetItem(group["title"])
            title_item.setData(Qt.ItemDataRole.UserRole, group)
            table.setItem(index, 0, title_item)
            table.setItem(index, 1, QTableWidgetItem(group["kind"]))
            table.setItem(index, 2, QTableWidgetItem(str(group["members"])))
        self.bus.groups_changed.emit()
        listable = sum(1 for g in groups if g.get("listable"))
        self.hint.setText(f"{len(groups)} chats loaded — {listable} with a member list.")

    def _on_public(self, provider: str, results: list) -> None:
        self._public = results
        self.public_table.setRowCount(0)
        for entry in results:
            index = self.public_table.rowCount()
            self.public_table.insertRow(index)
            title_item = QTableWidgetItem(entry["title"])
            title_item.setData(Qt.ItemDataRole.UserRole, entry)
            self.public_table.setItem(index, 0, title_item)
            self.public_table.setItem(index, 1, QTableWidgetItem(entry["kind"]))
            self.public_table.setItem(index, 2, QTableWidgetItem(str(entry["members"])))
            self.public_table.setItem(
                index, 3, QTableWidgetItem("joined" if entry["joined"] else "not joined")
            )
        self.hint.setText(f"{len(results)} public chats found. Select and press Join.")

    def _on_contacts(self, provider: str, contacts: list) -> None:
        self.member_list.clear()
        self._members = contacts
        self.progress.setRange(0, 1); self.progress.setValue(1)
        self._apply_filter()
        self.hint.setText(
            f"{len(contacts)} contacts found. Tick the ones to add."
        )

    def _on_progress(self, provider: str, done: int, total: int) -> None:
        if total:
            self.progress.setRange(0, total)
            self.progress.setValue(done)
        else:
            self.progress.setRange(0, 0)

    def _on_members(self, provider: str, payload: dict) -> None:
        self._members = payload.get("members", [])
        self.progress.setRange(0, 1); self.progress.setValue(1)
        self._apply_filter()
        self.hint.setText(
            f"{len(self._members)} people found in {payload.get('group_title', 'group')}. "
            "Tick the ones to add."
        )

    def _member_text(self, member: dict) -> str:
        name = " ".join(p for p in [member["first_name"], member["last_name"]] if p) or "(no name)"
        handle = f"@{member['username']}" if member["username"] else "no username"
        source = f"  ·  {member['source']}" if member.get("source") else ""
        return f"{name}  ·  {handle}  ·  {member['tg_id']}{source}"

    def _apply_filter(self) -> None:
        self.member_list.clear()
        for member in self._members:
            if self.username_only.isChecked() and not member["username"]:
                continue
            item = QListWidgetItem(self._member_text(member))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, member["tg_id"])
            self.member_list.addItem(item)

    def _set_all(self, state: Qt.CheckState) -> None:
        for index in range(self.member_list.count()):
            self.member_list.item(index).setCheckState(state)

    def _add_selected(self) -> None:
        provider = self.app.provider
        if self._current_group is not None and provider in ("telegram", "discord"):
            existing = next((r for r in db.list_groups(provider)
                             if r["tg_id"] == self._current_group["tg_id"]), None)
            group_row = db.upsert_group(
                self._current_group["tg_id"], self._current_group["title"],
                existing["kind"] if existing else "group",
                existing["members"] if existing else 0, provider,
            )
        else:
            group_row = None
        by_id = {member["tg_id"]: member for member in self._members}
        added = updated = 0
        for index in range(self.member_list.count()):
            item = self.member_list.item(index)
            if item.checkState() != Qt.CheckState.Checked:
                continue
            member = by_id.get(item.data(Qt.ItemDataRole.UserRole))
            if member is None:
                continue
            _, created = db.add_target(
                member["tg_id"], member["username"], member["first_name"],
                member["last_name"], member.get("access_hash"), group_row, provider,
            )
            added += int(created)
            updated += int(not created)
        self.bus.targets_changed.emit()
        self.bus.groups_changed.emit()
        QMessageBox.information(
            self, "Added",
            f"{added} new people added, {updated} were already in your list.",
        )
