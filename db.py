import sqlite3
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "database", "etarkari.db")

def get_connection():
    """
    Returns a SQLite connection safe for Flask + AJAX usage
    """
    conn = sqlite3.connect(
        DB_PATH,
        timeout=10,              # 🔥 wait up to 10 seconds if DB is locked
        check_same_thread=False  # 🔥 required for web apps
    )
    conn.row_factory = sqlite3.Row
    return conn


def enable_wal_mode():
    """
    Enables WAL mode for better concurrent reads/writes.
    Should be called ONCE when app starts.
    """
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.close()