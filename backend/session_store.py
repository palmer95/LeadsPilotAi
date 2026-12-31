# session_store.py
#
# Per-visitor chat state, kept in MongoDB so a conversation survives a restart and
# works when each message is handled by a different gunicorn worker.
#
# If the database can't be reached the state stays in this process instead, which is
# no worse than the old in-memory behaviour.

import logging
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

from core import db

logger = logging.getLogger(__name__)

sessions_collection = db["chat_sessions"]

# MongoDB deletes a session this long after its last message.
SESSION_TTL = timedelta(hours=24)
# How many question/answer pairs the AI is reminded of. Also caps the cost of long chats.
MAX_HISTORY = 10
MAX_LOCAL_SESSIONS = 1000

_local: OrderedDict = OrderedDict()   # used only while the database is unavailable
_index_ready = False


def _key(company: str, session_id: str) -> str:
    return f"{company}:{session_id}"


def _ensure_index():
    global _index_ready
    if not _index_ready:
        sessions_collection.create_index("updated_at", expireAfterSeconds=int(SESSION_TTL.total_seconds()))
        _index_ready = True


def load(company: str, session_id: str) -> dict:
    """Returns {"sales_state": dict | None, "history": [{"user", "bot"}]}."""
    key = _key(company, session_id)
    doc = _local.get(key)
    if doc is None:
        try:
            doc = sessions_collection.find_one({"_id": key})
        except Exception as e:
            logger.warning("Could not load chat session: %s", e)
    doc = doc or {}
    return {"sales_state": doc.get("sales_state"), "history": list(doc.get("history") or [])}


def save(company: str, session_id: str, sales_state: dict, history: list) -> None:
    key = _key(company, session_id)
    fields = {
        "company": company,
        "sales_state": sales_state,
        "history": history[-MAX_HISTORY:],
        "updated_at": datetime.now(timezone.utc).replace(tzinfo=None),
    }
    try:
        _ensure_index()
        sessions_collection.update_one({"_id": key}, {"$set": fields}, upsert=True)
        _local.pop(key, None)
    except Exception as e:
        logger.error("Could not save chat session, keeping it in this process: %s", e)
        _local[key] = fields
        _local.move_to_end(key)
        while len(_local) > MAX_LOCAL_SESSIONS:
            _local.popitem(last=False)


def delete(company: str, session_id: str) -> None:
    key = _key(company, session_id)
    _local.pop(key, None)
    try:
        sessions_collection.delete_one({"_id": key})
    except Exception as e:
        logger.warning("Could not delete chat session: %s", e)
