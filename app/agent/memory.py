"""LangGraph checkpointer shared by both graphs.

One SQLite file apart from the app DB (Decision 4), WAL mode. Threads keep the
graphs apart: the conversation graph uses her phone number, the discharge graph
uses "discharge-<plan id>".
"""

import sqlite3
from functools import lru_cache

from langgraph.checkpoint.sqlite import SqliteSaver

from app.config import get_settings


@lru_cache
def get_checkpointer() -> SqliteSaver:
    conn = sqlite3.connect(get_settings().memory_db_path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    return SqliteSaver(conn)  # serialises access with its own lock
