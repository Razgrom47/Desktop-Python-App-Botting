# Telegram Studio

One desktop app for building message queries and sending them from your own
Telegram account to lists of people. PyQt6 front end, Telethon/MTProto under the
hood, SQLite for storage.

## Run from source

```bash
pip install -r requirements.txt
python app.py
```

## Build the single .exe

```bash
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean TelegramStudio.spec
```

Or just double-click **build.bat**. The result is `dist\TelegramStudio.exe` —
one file, no Python needed on the machine that runs it.

Move the exe anywhere. On first launch it creates a `data\` folder **next to
itself** (database, sessions, crash log). Keep the exe and `data\` together; if
you move the exe, move the folder too.

Nothing secret goes into the exe. `.env`, `data\` and `*.session` stay on disk
next to it.

## First run

1. **Sessions** page → paste your `api_id` / `api_hash` from
   [my.telegram.org/apps](https://my.telegram.org/apps) → **Save settings**.
2. Press **New session…**, enter your phone with country code, then the code
   Telegram sends you (and your 2FA password if set).
3. The `.session` file in `data/sessions/` keeps you signed in. The app reconnects
   automatically on next launch — no second script to run.

## The four things you do

| Page | What it's for |
|---|---|
| **Messages** | Reusable templates. Markdown works: `**bold**`, `[label](https://link)`. Optional inline link button per message. `{name}` and `{username}` are filled per recipient at send time. |
| **Queries** | An ordered collection of messages plus timing (delay range, typing indicator). Drag order with ↑/↓. |
| **Audience** | Everyone you can send to, filterable by the group they came from. Add someone by `@username`, or bulk-add from Discover. |
| **Discover** | Loads the groups you're already in, then lists their members so you can tick and add them. |
| **Send** | Pick a query, tick people, Start. Live progress, Stop anytime, dry-run mode. |
| **Sessions** | Switch sessions, re-login, log out, delete files, edit credentials and defaults. |

## Where things live

- `data/studio.db` — messages, queries, people, groups, settings, send history
- `data/sessions/*.session` — login tokens, **treat like passwords**
- `.env` — optional `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` fallback

`data/` and `.env` are gitignored.

## Smoke test

```bash
python app.py --selftest
```

Builds every screen and exits without connecting to Telegram.

## Reality check

Automating a user account violates Telegram's ToS. Low-volume personal use is
rarely actioned; a spam report or a burst of messages can get the account
rate-limited or banned, with no appeal. Keep delays human and audiences small.
