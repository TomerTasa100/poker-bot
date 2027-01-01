"""Every finished hand at the table, saved in one SQLite file.

Each hand is one row. A few plain columns are there for searching, and `record` holds the
whole hand as JSON: both players' cards, the five board cards as they lay in the deck,
every event in order with the bot's thinking time, the result and the bot's reasons.

    import sqlite3
    db = sqlite3.connect("data/hands.db")
    db.execute("SELECT name, SUM(won), COUNT(*) FROM hands GROUP BY name").fetchall()
"""

import json
import os
import sqlite3
import threading

DEFAULT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "hands.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS hands (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,         -- the person's name
    session TEXT NOT NULL,      -- one person at the table, through all their matches
    hand INTEGER NOT NULL,      -- the number of the hand in its session, from 1
    played_at TEXT NOT NULL,    -- when the hand ended, UTC, as 2026-12-31T22:10:05Z
    won INTEGER NOT NULL,       -- chips the person won, negative for a loss
    bot_version TEXT NOT NULL,
    record TEXT NOT NULL,       -- the whole hand as JSON
    UNIQUE (session, hand)
);
CREATE INDEX IF NOT EXISTS hands_by_name ON hands (name, played_at);
CREATE INDEX IF NOT EXISTS hands_by_time ON hands (played_at);
"""


class Store:
    """The hands file. One connection, shared by every request under a lock."""

    def __init__(self, path=DEFAULT):
        folder = os.path.dirname(os.path.abspath(path))
        os.makedirs(folder, exist_ok=True)
        self.path = path
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        with self.lock, self.db:
            self.db.executescript(SCHEMA)

    def save(self, record):
        """Save one finished hand, as `Match.record` makes it."""
        row = (record["name"], record["session"], record["hand"], record["played_at"],
               record["result"]["won"], record["bot_version"], json.dumps(record))
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO hands (name, session, hand, played_at, won, bot_version, record)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)", row)

    def hands(self, session):
        """The records of a session's hands, newest first."""
        with self.lock:
            rows = self.db.execute(
                "SELECT record FROM hands WHERE session = ? ORDER BY hand DESC", (session,)).fetchall()
        return [json.loads(record) for (record,) in rows]

    def hand(self, session, number):
        """The record of one hand of a session, or None."""
        with self.lock:
            row = self.db.execute(
                "SELECT record FROM hands WHERE session = ? AND hand = ?", (session, number)).fetchone()
        return json.loads(row[0]) if row else None

    def close(self):
        with self.lock:
            self.db.close()
