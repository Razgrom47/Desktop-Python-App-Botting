"""The send page, provider-aware, with parallel sending threads."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .. import db
from ..providers import PROVIDERS
from .state import AppState
from .widgets import Bus, Card, button, combo_box, muted


class SendPage(QWidget):
    def __init__(self, app: AppState, providers: dict, bus: Bus, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app = app
        self.providers = providers
        self.bus = bus
        self._targets: list[dict] = []
        self._total = 0
        self._query_name = ""
        self._build()
        bus.queries_changed.connect(self.reload_queries)
        bus.targets_changed.connect(self.reload_audience)
        bus.groups_changed.connect(self.reload_audience)
        app.provider_changed.connect(self._on_provider)
        for worker in providers.values():
            worker.send_progress.connect(self._on_progress)
            worker.send_finished.connect(self._on_finished)
            worker.flood_wait.connect(self._on_flood)
        self._on_provider(self.app.provider)
        self.reload_audience()
        self.reload_queries()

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

        query_card = Card("Query to send", "the ordered messages")
        self.query_combo = combo_box()
        self.query_combo.currentIndexChanged.connect(self._on_query_changed)
        query_card.body.addWidget(self.query_combo)
        self.query_info = muted("No queries yet — create one on the Queries page.")
        query_card.body.addWidget(self.query_info)
        left_layout.addWidget(query_card)

        audience = Card("Audience", "tick everyone who should get it")
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Group:"))
        self.group_filter = combo_box()
        self.group_filter.currentIndexChanged.connect(self.reload_audience)
        filter_row.addWidget(self.group_filter, 1)
        audience.body.addLayout(filter_row)

        self.target_list = QListWidget()
        self.target_list.itemChanged.connect(self._update_summary)
        audience.body.addWidget(self.target_list, 1)

        tick_row = QHBoxLayout()
        all_btn = button("All", "ghost")
        all_btn.clicked.connect(lambda: self._tick_all(True))
        none_btn = button("None", "ghost")
        none_btn.clicked.connect(lambda: self._tick_all(False))
        self.audience_count = muted("0 selected")
        tick_row.addWidget(all_btn)
        tick_row.addWidget(none_btn)
        tick_row.addStretch(1)
        tick_row.addWidget(self.audience_count)
        audience.body.addLayout(tick_row)
        left_layout.addWidget(audience, 1)
        split.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)

        options = Card("Options")
        gaps = QHBoxLayout()
        gaps.addWidget(muted("Delay"))
        self.gap_min = QSpinBox() if False else None
        from PyQt6.QtWidgets import QDoubleSpinBox
        self.gap_min = QDoubleSpinBox()
        self.gap_max = QDoubleSpinBox()
        for box in (self.gap_min, self.gap_max):
            box.setRange(0.0, 3600.0)
            box.setDecimals(1)
            box.setSuffix(" s")
        gaps.addWidget(self.gap_min)
        gaps.addWidget(muted("to"))
        gaps.addWidget(self.gap_max)
        gaps.addStretch(1)
        options.body.addLayout(gaps)

        thread_row = QHBoxLayout()
        thread_row.addWidget(muted("Parallel threads"))
        self.concurrent = QSpinBox()
        self.concurrent.setRange(1, 8)
        self.concurrent.setValue(2)
        self.concurrent.setToolTip(
            "How many recipients are messaged at the same time. Higher is faster but "
            "much more likely to trip rate limits — 2 to 3 is the safe zone."
        )
        thread_row.addWidget(self.concurrent)
        thread_row.addStretch(1)
        options.body.addLayout(thread_row)

        self.typing_check = QCheckBox("Typing indicator (where supported)")
        self.typing_check.setChecked(True)
        self.markdown_check = QCheckBox("Markdown links / formatting")
        self.markdown_check.setChecked(True)
        self.silent_check = QCheckBox("Silent delivery (no notification sound)")
        self.dry_check = QCheckBox("Dry run (log only, send nothing)")
        for box in (self.typing_check, self.markdown_check, self.silent_check, self.dry_check):
            options.body.addWidget(box)
        right_layout.addWidget(options)

        review = Card("Review and send")
        self.summary = QLabel("Nothing selected.")
        self.summary.setWordWrap(True)
        review.body.addWidget(self.summary)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        review.body.addWidget(self.progress)
        self.status = muted("Idle.")
        review.body.addWidget(self.status)
        actions = QHBoxLayout()
        self.start_btn = button("Start sending", "primary")
        self.start_btn.clicked.connect(self._start)
        self.stop_btn = button("Stop", "danger")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop)
        actions.addWidget(self.start_btn, 1)
        actions.addWidget(self.stop_btn)
        review.body.addLayout(actions)
        right_layout.addWidget(review, 1)
        split.addWidget(right)

        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)

    # -------------------------------------------------- provider switching
    def _on_provider(self, provider: str) -> None:
        self.reload_audience()
        self.reload_queries()

    # -------------------------------------------------- data
    def reload_queries(self) -> None:
        keep = self.query_combo.currentData()
        self.query_combo.blockSignals(True)
        self.query_combo.clear()
        for row in db.list_queries():
            self.query_combo.addItem(f"{row['name']}  ·  {row['items']} msg", row["id"])
        self.query_combo.setCurrentIndex(max(0, self.query_combo.findData(keep))
                                         if self.query_combo.count() else -1)
        self.query_combo.blockSignals(False)
        self._on_query_changed()

    def _on_query_changed(self) -> None:
        qid = self.query_combo.currentData()
        if qid is None:
            self.query_info.setText("No queries yet — create one on the Queries page.")
            self.summary.setText("Nothing selected.")
            return
        query = db.get_query(int(qid))
        if query is None:
            return
        self.gap_min.setValue(float(query["gap_min"]))
        self.gap_max.setValue(float(query["gap_max"]))
        self.typing_check.setChecked(bool(query["typing"]))
        items = db.query_items(int(qid))
        self.query_info.setText(f"{len(items)} messages, sent in order")
        self._update_summary()

    def reload_audience(self) -> None:
        provider = self.app.provider
        checked = {target["tg_id"] for target in self._checked_targets()}
        current_filter = self.group_filter.currentData() if self.group_filter.count() else None
        self.group_filter.blockSignals(True)
        self.group_filter.clear()
        self.group_filter.addItem(f"All {PROVIDERS[provider]['name']} groups", None)
        for row in db.list_groups(provider):
            self.group_filter.addItem(row["title"], row["id"])
        self.group_filter.setCurrentIndex(max(0, self.group_filter.findData(current_filter)))
        self.group_filter.blockSignals(False)

        group_id = self.group_filter.currentData()
        self._targets = [dict(row) for row in db.list_targets(provider, group_id, "")]
        self.target_list.blockSignals(True)
        self.target_list.clear()
        for target in self._targets:
            name = " ".join(p for p in [target["first_name"], target["last_name"]] if p) \
                or f"id {target['tg_id']}"
            handle = f"  @{target['username']}" if target["username"] else ""
            item = QListWidgetItem(f"{name}{handle}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if target["tg_id"] in checked else Qt.CheckState.Unchecked
            )
            self.target_list.addItem(item)
        self.target_list.blockSignals(False)
        self._update_summary()

    def _tick_all(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for index in range(self.target_list.count()):
            self.target_list.item(index).setCheckState(state)

    def _checked_targets(self) -> list[dict]:
        picked = []
        for index in range(self.target_list.count()):
            item = self.target_list.item(index)
            if item.checkState() == Qt.CheckState.Checked and index < len(self._targets):
                picked.append(self._targets[index])
        return picked

    def _update_summary(self) -> None:
        targets = self._checked_targets()
        self.audience_count.setText(f"{len(targets)} selected")
        qid = self.query_combo.currentData()
        if qid is None:
            self.summary.setText("Nothing selected.")
            return
        messages = db.query_items(int(qid))
        total = len(targets) * len(messages)
        if not total:
            self.summary.setText("Pick a query and at least one person.")
            return
        avg_gap = (self.gap_min.value() + self.gap_max.value()) / 2
        threads = self.concurrent.value()
        per_target = len(messages) * (avg_gap + (3 if self.typing_check.isChecked() else 0))
        estimate = per_target * len(targets) / max(1, threads)
        self.summary.setText(
            f"<b>{PROVIDERS[self.app.provider]['name']}</b>: "
            f"{len(targets)} people × {len(messages)} messages = <b>{total} messages</b><br>"
            f"About {int(estimate // 60)}m {int(estimate % 60)}s with {threads} thread(s)."
        )

    # -------------------------------------------------- actions
    def _start(self) -> None:
        qid = self.query_combo.currentData()
        if qid is None:
            QMessageBox.information(self, "No query", "Create a query on the Queries page first.")
            return
        rows = db.query_items(int(qid))
        if not rows:
            QMessageBox.information(self, "Empty query", "That query has no messages in it yet.")
            return
        targets = self._checked_targets()
        if not targets:
            QMessageBox.information(self, "No audience", "Tick at least one person to send to.")
            return
        messages = [
            {
                "title": row["title"],
                "body": row["body"],
                "media_path": row["media_path"],
                "media_kind": row["media_kind"],
            }
            for row in rows
        ]
        options = {
            "typing": self.typing_check.isChecked(),
            "markdown": self.markdown_check.isChecked(),
            "silent": self.silent_check.isChecked(),
            "dry_run": self.dry_check.isChecked(),
            "gap_min": self.gap_min.value(),
            "gap_max": self.gap_max.value(),
            "concurrent": self.concurrent.value(),
            "query_name": self.query_combo.currentText(),
        }
        total = len(targets) * len(messages)
        self._total = total
        self._query_name = options["query_name"]
        self.progress.setRange(0, total)
        self.progress.setValue(0)
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.status.setText(f"Sending {total} messages on {PROVIDERS[self.app.provider]['name']}…")
        self.worker.send_plan(targets, messages, options)

    def _stop(self) -> None:
        self.worker.cancel_send()
        self.stop_btn.setEnabled(False)
        self.status.setText("Stopping…")

    def _on_flood(self, seconds: int) -> None:
        self.status.setText(f"Rate limited — waiting {seconds}s…")

    def _on_progress(self, payload: dict) -> None:
        total = payload.get("total", 0)
        if total:
            self.progress.setRange(0, total)
        self.progress.setValue(payload.get("done", 0))
        self.status.setText(f"{payload.get('done', 0)}/{total} · {payload.get('text', '')[:70]}")

    def _on_finished(self, payload: dict) -> None:
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        sent, failed = payload.get("sent", 0), payload.get("failed", 0)
        note = "stopped early" if payload.get("aborted") else "finished"
        self.status.setText(f"{note}: {sent} sent, {failed} failed")
        db.log_send(
            f"{len(self._checked_targets())} people",
            payload.get("query_name", self._query_name),
            note,
            f"sent={sent} failed={failed}",
            payload.get("provider", self.app.provider),
        )
