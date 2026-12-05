"""SQLite storage. Owned exclusively by the GUI thread."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT NOT NULL DEFAULT '',
    body         TEXT NOT NULL,
    button_label TEXT NOT NULL DEFAULT '',
    button_url   TEXT NOT NULL DEFAULT '',
    buttons      TEXT NOT NULL DEFAULT '[]',
    media_path   TEXT NOT NULL DEFAULT '',
    media_kind   TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS queries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    gap_min     REAL NOT NULL DEFAULT 6,
    gap_max     REAL NOT NULL DEFAULT 18,
    typing      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS query_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    query_id   INTEGER NOT NULL REFERENCES queries(id) ON DELETE CASCADE,
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    position   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS groups (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id       INTEGER NOT NULL UNIQUE,
    title       TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'group',
    members     INTEGER NOT NULL DEFAULT 0,
    last_synced TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS targets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id       INTEGER NOT NULL UNIQUE,
    username    TEXT NOT NULL DEFAULT '',
    first_name  TEXT NOT NULL DEFAULT '',
    last_name   TEXT NOT NULL DEFAULT '',
    access_hash INTEGER,
    added_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS target_groups (
    target_id INTEGER NOT NULL REFERENCES targets(id) ON DELETE CASCADE,
    group_id  INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    PRIMARY KEY (target_id, group_id)
);

CREATE TABLE IF NOT EXISTS send_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    target_name TEXT NOT NULL DEFAULT '',
    query_name  TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT '',
    detail      TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_query_items ON query_items(query_id, position);
CREATE INDEX IF NOT EXISTS idx_targets_username ON targets(username);
"""


def now() -> str:
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def init(path: Path) -> sqlite3.Connection:
    global _conn
    if _conn is not None:
        return _conn
    path.parent.mkdir(parents=True, exist_ok=True)
    _conn = sqlite3.connect(str(path), check_same_thread=False)
    _conn.row_factory = sqlite3.Row
    _conn.execute("PRAGMA foreign_keys = ON")
    _conn.executescript(SCHEMA)
    _ensure_columns()
    _migrate_button_rows()
    _conn.commit()
    return _conn


def _ensure_columns() -> None:
    """Add columns introduced after the first release to existing databases."""
    c = conn()
    existing = {row["name"] for row in c.execute("PRAGMA table_info(messages)")}
    for name, ddl in (
        ("buttons", "TEXT NOT NULL DEFAULT '[]'"),
        ("media_path", "TEXT NOT NULL DEFAULT ''"),
        ("media_kind", "TEXT NOT NULL DEFAULT ''"),
    ):
        if name not in existing:
            c.execute(f"ALTER TABLE messages ADD COLUMN {name} {ddl}")

    for table in ("targets", "groups", "send_log"):
        cols = {row["name"] for row in c.execute(f"PRAGMA table_info({table})")}
        if "provider" not in cols:
            c.execute(f"ALTER TABLE {table} ADD COLUMN provider TEXT NOT NULL DEFAULT 'telegram'")
        c.execute(f"UPDATE {table} SET provider='telegram' WHERE provider=''")


def _migrate_button_rows() -> None:
    """Turn the old single button_label/button_url pair into a button row."""
    c = conn()
    for row in c.execute("SELECT id, button_label, button_url, buttons FROM messages").fetchall():
        if (row["buttons"] or "[]").strip() not in ("", "[]"):
            continue
        label = (row["button_label"] or "").strip()
        url = (row["button_url"] or "").strip()
        if label and url:
            rows = [[{"label": label, "url": url}]]
            c.execute("UPDATE messages SET buttons=? WHERE id=?", (json.dumps(rows), row["id"]))


def conn() -> sqlite3.Connection:
    if _conn is None:
        raise RuntimeError("db.init() was not called")
    return _conn


# ---------------------------------------------------------------- messages
def list_messages(search: str = "") -> list[sqlite3.Row]:
    sql = "SELECT * FROM messages"
    args: tuple = ()
    if search:
        sql += " WHERE body LIKE ? OR title LIKE ?"
        args = (f"%{search}%", f"%{search}%")
    sql += " ORDER BY id DESC"
    return conn().execute(sql, args).fetchall()


def get_message(mid: int) -> sqlite3.Row | None:
    return conn().execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()


def add_message(title: str, body: str, buttons: str = "[]", media_path: str = "",
                media_kind: str = "") -> int:
    cur = conn().execute(
        """INSERT INTO messages(title, body, buttons, media_path, media_kind, created_at)
           VALUES (?,?,?,?,?,?)""",
        (title, body, buttons, media_path, media_kind, now()),
    )
    conn().commit()
    return int(cur.lastrowid)


def update_message(mid: int, title: str, body: str, buttons: str, media_path: str,
                   media_kind: str) -> None:
    conn().execute(
        "UPDATE messages SET title=?, body=?, buttons=?, media_path=?, media_kind=? WHERE id=?",
        (title, body, buttons, media_path, media_kind, mid),
    )
    conn().commit()


def parse_buttons(raw: str | None) -> list[list[dict]]:
    """JSON -> [[{label,url}, ...], ...] keeping only complete buttons."""
    try:
        data = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    rows: list[list[dict]] = []
    for row in data:
        items = row if isinstance(row, list) else [row]
        clean = []
        for item in items:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label", "")).strip()
            url = str(item.get("url", "")).strip()
            if label and url:
                clean.append({"label": label, "url": url})
        if clean:
            rows.append(clean)
    return rows


def message_payload(row: sqlite3.Row) -> dict:
    """Shape a message row for the sender."""
    keys = row.keys()
    return {
        "title": row["title"],
        "body": row["body"],
        "buttons": parse_buttons(row["buttons"] if "buttons" in keys else "[]"),
        "media_path": row["media_path"] if "media_path" in keys else "",
        "media_kind": row["media_kind"] if "media_kind" in keys else "",
    }


def delete_message(mid: int) -> None:
    conn().execute("DELETE FROM messages WHERE id=?", (mid,))
    conn().commit()


# ---------------------------------------------------------------- queries
def list_queries() -> list[sqlite3.Row]:
    return conn().execute(
        """SELECT q.*, (SELECT COUNT(*) FROM query_items qi WHERE qi.query_id = q.id) AS items
           FROM queries q ORDER BY q.name COLLATE NOCASE"""
    ).fetchall()


def get_query(qid: int) -> sqlite3.Row | None:
    return conn().execute("SELECT * FROM queries WHERE id=?", (qid,)).fetchone()


def add_query(name: str, description: str = "", gap_min: float = 6.0,
              gap_max: float = 18.0, typing: int = 1) -> int:
    cur = conn().execute(
        "INSERT INTO queries(name, description, gap_min, gap_max, typing, created_at) VALUES (?,?,?,?,?,?)",
        (name, description, gap_min, gap_max, typing, now()),
    )
    conn().commit()
    return int(cur.lastrowid)


def update_query(qid: int, name: str, description: str, gap_min: float,
                 gap_max: float, typing: int) -> None:
    conn().execute(
        "UPDATE queries SET name=?, description=?, gap_min=?, gap_max=?, typing=? WHERE id=?",
        (name, description, gap_min, gap_max, typing, qid),
    )
    conn().commit()


def delete_query(qid: int) -> None:
    conn().execute("DELETE FROM queries WHERE id=?", (qid,))
    conn().commit()


def query_items(qid: int) -> list[sqlite3.Row]:
    return conn().execute(
        """SELECT qi.id AS item_id, qi.position, qi.message_id, m.title, m.body,
                  m.buttons, m.media_path, m.media_kind
           FROM query_items qi JOIN messages m ON m.id = qi.message_id
           WHERE qi.query_id = ? ORDER BY qi.position, qi.id""",
        (qid,),
    ).fetchall()


def add_query_item(qid: int, message_id: int) -> bool:
    exists = conn().execute(
        "SELECT 1 FROM query_items WHERE query_id=? AND message_id=?", (qid, message_id)
    ).fetchone()
    if exists:
        return False
    row = conn().execute(
        "SELECT COALESCE(MAX(position), -1) + 1 AS nxt FROM query_items WHERE query_id=?", (qid,)
    ).fetchone()
    conn().execute(
        "INSERT INTO query_items(query_id, message_id, position) VALUES (?,?,?)",
        (qid, message_id, row["nxt"]),
    )
    conn().commit()
    return True


def remove_query_item(item_id: int) -> None:
    conn().execute("DELETE FROM query_items WHERE id=?", (item_id,))
    conn().commit()
    _renumber()


def move_query_item(item_id: int, delta: int) -> None:
    row = conn().execute("SELECT * FROM query_items WHERE id=?", (item_id,)).fetchone()
    if row is None:
        return
    siblings = conn().execute(
        "SELECT id FROM query_items WHERE query_id=? ORDER BY position, id", (row["query_id"],)
    ).fetchall()
    ids = [r["id"] for r in siblings]
    idx = ids.index(item_id)
    target = idx + delta
    if not 0 <= target < len(ids):
        return
    ids[idx], ids[target] = ids[target], ids[idx]
    _apply_order(ids)


def _renumber() -> None:
    for q in conn().execute("SELECT id FROM queries").fetchall():
        ids = [r["id"] for r in conn().execute(
            "SELECT id FROM query_items WHERE query_id=? ORDER BY position, id", (q["id"],))]
        _apply_order(ids)


def _apply_order(ordered_ids: list[int]) -> None:
    c = conn()
    for position, item_id in enumerate(ordered_ids):
        c.execute("UPDATE query_items SET position=? WHERE id=?", (position, item_id))
    c.commit()


# ---------------------------------------------------------------- groups
def upsert_group(tg_id: int, title: str, kind: str, members: int,
                 provider: str = "telegram") -> int:
    c = conn()
    row = c.execute(
        "SELECT id FROM groups WHERE tg_id=? AND provider=?",
        (tg_id, provider),
    ).fetchone()
    if row:
        c.execute("UPDATE groups SET title=?, kind=?, members=?, last_synced=? WHERE id=?",
                  (title, kind, members, now(), row["id"]))
        c.commit()
        return int(row["id"])
    cur = c.execute(
        "INSERT INTO groups(tg_id, title, kind, members, provider, last_synced) VALUES (?,?,?,?,?,?)",
        (tg_id, title, kind, members, provider, now()),
    )
    c.commit()
    return int(cur.lastrowid)


def list_groups(provider: str = "telegram") -> list[sqlite3.Row]:
    return conn().execute(
        """SELECT g.*, (SELECT COUNT(*) FROM target_groups tg WHERE tg.group_id = g.id) AS people
           FROM groups g WHERE g.provider = ? ORDER BY g.title COLLATE NOCASE""",
        (provider,),
    ).fetchall()


def delete_group(gid: int) -> None:
    conn().execute("DELETE FROM groups WHERE id=?", (gid,))
    conn().commit()


# ---------------------------------------------------------------- targets
def add_target(tg_id: int, username: str, first_name: str, last_name: str,
               access_hash: int | None = None, group_id: int | None = None,
               provider: str = "telegram") -> tuple[int, bool]:
    c = conn()
    row = c.execute(
        "SELECT id FROM targets WHERE tg_id=? AND provider=?",
        (tg_id, provider),
    ).fetchone()
    if row:
        tid, created = int(row["id"]), False
        c.execute(
            """UPDATE targets SET username=?, first_name=?, last_name=?,
                      access_hash=COALESCE(?, access_hash) WHERE id=?""",
            (username, first_name, last_name, access_hash, tid),
        )
    else:
        cur = c.execute(
            """INSERT INTO targets(tg_id, username, first_name, last_name, access_hash,
                          provider, added_at)
               VALUES (?,?,?,?,?,?,?)""",
            (tg_id, username, first_name, last_name, access_hash, provider, now()),
        )
        tid, created = int(cur.lastrowid), True
    if group_id is not None:
        c.execute("INSERT OR IGNORE INTO target_groups(target_id, group_id) VALUES (?,?)",
                  (tid, group_id))
    c.commit()
    return tid, created


def list_targets(provider: str = "telegram", group_id: int | None = None,
                 search: str = "") -> list[sqlite3.Row]:
    sql = """SELECT t.*,
                    (SELECT group_concat(g.title, ', ')
                       FROM target_groups tg JOIN groups g ON g.id = tg.group_id
                      WHERE tg.target_id = t.id) AS group_names
             FROM targets t"""
    clauses, args = ["t.provider = ?"], [provider]
    if group_id is not None:
        clauses.append("t.id IN (SELECT target_id FROM target_groups WHERE group_id=?)")
        args.append(group_id)
    if search:
        clauses.append("(t.username LIKE ? OR t.first_name LIKE ? OR t.last_name LIKE ? OR CAST(t.tg_id AS TEXT) LIKE ?)")
        args += [f"%{search}%"] * 4
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY t.first_name COLLATE NOCASE, t.username COLLATE NOCASE"
    return conn().execute(sql, args).fetchall()


def delete_targets(ids: list[int]) -> None:
    if not ids:
        return
    marks = ",".join("?" * len(ids))
    conn().execute(f"DELETE FROM targets WHERE id IN ({marks})", ids)
    conn().commit()


# ---------------------------------------------------------------- log
def log_send(target_name: str, query_name: str, status: str, detail: str = "",
             provider: str = "telegram") -> None:
    conn().execute(
        "INSERT INTO send_log(created_at, target_name, query_name, status, detail, provider) "
        "VALUES (?,?,?,?,?,?)",
        (now(), target_name, query_name, status, detail, provider),
    )
    conn().commit()


def list_log(limit: int = 300) -> list[sqlite3.Row]:
    return conn().execute(
        "SELECT * FROM send_log ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()


# ---------------------------------------------------------------- settings
def settings() -> dict[str, str]:
    return {r["key"]: r["value"] for r in conn().execute("SELECT * FROM settings")}


def get_setting(key: str, default: str = "") -> str:
    row = conn().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    conn().execute(
        "INSERT INTO settings(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )
    conn().commit()


def set_settings(values: dict[str, str]) -> None:
    for key, value in values.items():
        set_setting(key, value)
