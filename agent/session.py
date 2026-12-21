"""Each chat's saved SDK session: private to its owner, and fresh again after the warehouse reloads."""

import datetime as dt
import json
import os
import re
from pathlib import Path

from agent import db
from app.contract import Answer

# Under HOME, which docker-compose sets to /app/.home, so the file outlives a restart (and git ignores .home/).
STORE = Path(os.environ.get("HOME", ".")) / ".sessions.json"
RELOADED = "The warehouse has been reloaded since this chat started, so I started a fresh conversation rather than reuse older numbers."


class NotOwner(Exception):
    """The chat exists but belongs to someone else."""


def load() -> dict:
    return json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else {}


def save(chat_id: str, user: str, loaded_at: str, session_id: str, spent: float) -> None:
    """Record the chat's session, owner, the load it started on, and the session's running cost."""
    sessions = load()
    sessions[chat_id] = {"user": user, "loaded_at": loaded_at, "session_id": session_id, "spent": spent}
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(sessions, indent=2), encoding="utf-8")


def lookup(chat_id: str, user: str, loaded_at: str) -> tuple[str | None, float, str | None]:
    """Return the session to resume and what it has cost so far, or a fresh start with a note on why."""
    saved = load().get(chat_id)
    if not saved:
        return None, 0.0, None
    if saved["user"] != user:
        raise NotOwner(chat_id)
    if saved["loaded_at"] != loaded_at:
        return None, 0.0, RELOADED
    return saved["session_id"], saved["spent"], None


# ---------- Chat history (for the "Chats" list in the page) ----------

# One file per chat with its owner and every question and answer, so the page can list a user's chats and redraw
# one when it's reopened. The SDK's transcript is what the agent resumes from; this is only what the page shows.
HISTORY = STORE.parent / ".chats"
_SAFE_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")   # the chat id becomes a file name, so allow nothing else


def _history_file(chat_id: str) -> Path | None:
    return HISTORY / f"{chat_id}.json" if _SAFE_ID.match(chat_id or "") else None


def record_turn(chat_id: str, user: str, question: str, turn: Answer) -> None:
    """Add one question and its answer to the chat's history; never to someone else's chat."""
    path = _history_file(chat_id)
    if path is None:
        return
    chat = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"user": user, "title": "", "turns": []}
    if chat["user"] != user:
        return
    now = dt.datetime.now().isoformat(timespec="seconds")
    chat["title"] = chat["title"] or question.strip()[:80]
    chat["updated"] = now
    # The SDK message log is large and only for the live panel, so it isn't kept.
    chat["turns"].append({"question": question, "at": now, "answer": turn.model_dump(exclude={"messages"})})
    HISTORY.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(chat, default=str), encoding="utf-8")


def list_chats(user: str) -> list[dict]:
    """This user's chats, newest first: id, title, when it was last used and how many questions it holds."""
    chats = []
    for path in HISTORY.glob("*.json") if HISTORY.exists() else []:
        chat = json.loads(path.read_text(encoding="utf-8"))
        if chat.get("user") == user:
            chats.append({"chat_id": path.stem, "title": chat["title"], "updated": chat.get("updated", ""),
                          "questions": len(chat["turns"])})
    return sorted(chats, key=lambda c: c["updated"], reverse=True)


def chat_turns(chat_id: str, user: str) -> list[dict]:
    """Every question and answer of one chat; NotOwner when it's missing or belongs to someone else."""
    path = _history_file(chat_id)
    chat = json.loads(path.read_text(encoding="utf-8")) if path and path.exists() else None
    if not chat or chat["user"] != user:
        raise NotOwner(chat_id)
    return chat["turns"]


def last_load() -> str:
    """When the warehouse last loaded: CONTROL.C_LOAD_DATES gets a new REC_UPDT_TS on every load."""
    rows = db.run("SELECT TO_VARCHAR(MAX(REC_UPDT_TS)) AS loaded_at FROM CONTROL.C_LOAD_DATES")
    return str(rows[0]["loaded_at"]) if rows else "unknown"
