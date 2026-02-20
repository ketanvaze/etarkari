import sqlite3
import os
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "etarkari.db")

conn = sqlite3.connect(DB_PATH)
cursor = conn.cursor()

# ============================
# USERS TABLE (DEV RESET MODE)
# ============================
# ⚠️ Comment DROP in production
cursor.execute("DROP TABLE IF EXISTS users")

cursor.execute("""
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL
)
""")

# Create default broker (admin role)
password = generate_password_hash("2611")
cursor.execute("""
INSERT INTO users (username, password_hash, role)
VALUES (?, ?, ?)
""", ("cubix", password, "admin"))


# ============================
# ITEM MASTER (USER-SPECIFIC)
# ============================
cursor.execute("""
CREATE TABLE IF NOT EXISTS item_master (
    item_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    item_name TEXT NOT NULL,
    aadat REAL DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES users(id)
)
""")


# ============================
# FARMER MASTER (USER-SPECIFIC)
# ============================
cursor.execute("""
CREATE TABLE IF NOT EXISTS farmer_master (
    farmer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    farmer_name TEXT NOT NULL,
    farmer_mobile TEXT,
    farmer_city TEXT,
    pending_amount REAL DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES users(id)
)
""")

conn.commit()
conn.close()

print("✅ Database initialized successfully")
print("📍 DB Path:", DB_PATH)
print("👤 Default admin created: cubix / 2611")