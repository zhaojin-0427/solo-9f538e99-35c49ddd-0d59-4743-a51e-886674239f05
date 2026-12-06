"""SQLite 持久层：节次、计时标记、证据三类数据。"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS quarter (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    title             TEXT NOT NULL,
    stored_name       TEXT NOT NULL,
    original_name     TEXT NOT NULL,
    mime              TEXT NOT NULL DEFAULT 'video/mp4',
    size              INTEGER NOT NULL DEFAULT 0,
    duration          REAL,
    initial_remaining INTEGER NOT NULL DEFAULT 600,
    created_at        TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS marker (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    quarter_id INTEGER NOT NULL REFERENCES quarter(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('start', 'stop', 'adjust')),
    sec        INTEGER NOT NULL,
    remaining  INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_marker_quarter_sec ON marker(quarter_id, sec, id);

CREATE TABLE IF NOT EXISTS evidence (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    quarter_id      INTEGER NOT NULL REFERENCES quarter(id) ON DELETE CASCADE,
    query_reading   INTEGER NOT NULL,
    hit_start       INTEGER NOT NULL,
    hit_end         INTEGER NOT NULL,
    seg_start       INTEGER NOT NULL,
    seg_end         INTEGER NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('confirmed', 'pending')),
    mismatch_json   TEXT,
    mismatch_text   TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    confirmed_at    TEXT,
    -- 同一节次、同一片段、同一原读数的重复确认只保留一条
    UNIQUE (quarter_id, seg_start, seg_end, query_reading)
);
CREATE INDEX IF NOT EXISTS idx_evidence_quarter ON evidence(quarter_id, status);
"""


def init_db(db_path: str | Path) -> None:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DB_PATH"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        g.db = conn
    return g.db


def close_db(_exc: BaseException | None = None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None
