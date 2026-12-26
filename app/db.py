"""SQLite storage. One connection guarded by a lock; statements are short, so this is not a bottleneck."""
import json
import sqlite3
import threading
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS tenants(id TEXT PRIMARY KEY, api_key TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ndrs(
  tenant TEXT, awb TEXT, ndr TEXT, attempted_at TEXT, seen_at TEXT, handled INTEGER DEFAULT 0,
  PRIMARY KEY(tenant, awb));
CREATE TABLE IF NOT EXISTS conversations(
  id TEXT PRIMARY KEY, token TEXT UNIQUE, tenant TEXT, awb TEXT, source TEXT, ndr TEXT,
  brand TEXT, reason TEXT, lang TEXT, status TEXT, state TEXT DEFAULT '{}', outcome TEXT, note TEXT,
  created_at TEXT, last_customer_at TEXT, last_agent_at TEXT, reminded_at TEXT, resolved_at TEXT,
  llm_in INTEGER DEFAULT 0, llm_out INTEGER DEFAULT 0, llm_inr REAL DEFAULT 0);
CREATE INDEX IF NOT EXISTS conv_awb ON conversations(tenant, awb);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY, conv_id TEXT, sender TEXT, text TEXT, at TEXT);
CREATE INDEX IF NOT EXISTS msg_conv ON messages(conv_id);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, conv_id TEXT, awb TEXT, kind TEXT, detail TEXT, at TEXT);
CREATE INDEX IF NOT EXISTS ev_conv ON events(conv_id);
CREATE TABLE IF NOT EXISTS outbox(
  id INTEGER PRIMARY KEY, conv_id TEXT, kind TEXT, payload TEXT, key TEXT UNIQUE,
  status TEXT, attempts INTEGER DEFAULT 0, error TEXT, created_at TEXT, done_at TEXT);
CREATE TABLE IF NOT EXISTS optouts(tenant TEXT, phone_hash TEXT, at TEXT, PRIMARY KEY(tenant, phone_hash));
CREATE TABLE IF NOT EXISTS disputes(
  conv_id TEXT PRIMARY KEY, awb TEXT, city TEXT, status TEXT DEFAULT 'open', at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS calls(
  conv_id TEXT PRIMARY KEY, status TEXT, placed_at TEXT, answered_at TEXT, ended_at TEXT, day TEXT);
CREATE TABLE IF NOT EXISTS telegram(chat_id INTEGER PRIMARY KEY, conv_id TEXT);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""


class DB:
    def __init__(self, path):
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        if "phone_hash" not in {c["name"] for c in self.all("PRAGMA table_info(conversations)")}:
            self.run("ALTER TABLE conversations ADD COLUMN phone_hash TEXT")
        if "via" not in {c["name"] for c in self.all("PRAGMA table_info(messages)")}:
            self.run("ALTER TABLE messages ADD COLUMN via TEXT")
        if "by" not in {c["name"] for c in self.all("PRAGMA table_info(messages)")}:
            self.run('ALTER TABLE messages ADD COLUMN "by" TEXT')
        self.run("CREATE INDEX IF NOT EXISTS conv_phone ON conversations(tenant, phone_hash)")

    def run(self, sql, *args):
        with self.lock:
            return self.conn.execute(sql, args).lastrowid

    def all(self, sql, *args):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, *args):
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    @contextmanager
    def tx(self):
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")

    def update_conv(self, conv_id, **fields):
        if "state" in fields and not isinstance(fields["state"], str):
            fields["state"] = json.dumps(fields["state"], ensure_ascii=False)
        cols = ", ".join(f"{k}=?" for k in fields)
        self.run(f"UPDATE conversations SET {cols} WHERE id=?", *fields.values(), conv_id)
