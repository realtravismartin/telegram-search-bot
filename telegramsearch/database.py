"""SQLite database with FTS5 full-text search for Telegram messages."""

import sqlite3
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class Database:
    """Manages the SQLite database with FTS5 search index."""

    def __init__(self, db_path: str = "telegramsearch.db"):
        self.db_path = db_path
        self.conn: Optional[sqlite3.Connection] = None

    def connect(self) -> None:
        """Open database connection and initialize schema."""
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._create_tables()
        logger.info("Database initialized at %s", self.db_path)

    def close(self) -> None:
        """Close the database connection."""
        if self.conn:
            self.conn.close()
            self.conn = None

    def _create_tables(self) -> None:
        """Create all tables and FTS5 virtual table."""
        cur = self.conn.cursor()

        # Tracked channels/groups
        cur.execute("""
            CREATE TABLE IF NOT EXISTS channels (
                chat_id         INTEGER PRIMARY KEY,
                title           TEXT NOT NULL,
                username        TEXT,
                chat_type       TEXT NOT NULL DEFAULT 'channel',
                added_by        INTEGER,
                added_at        TEXT NOT NULL DEFAULT (datetime('now')),
                message_count   INTEGER NOT NULL DEFAULT 0,
                is_active       INTEGER NOT NULL DEFAULT 1
            )
        """)

        # Indexed messages
        cur.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id         INTEGER NOT NULL,
                message_id      INTEGER NOT NULL,
                sender_name     TEXT,
                text            TEXT NOT NULL,
                date            TEXT NOT NULL,
                indexed_at      TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (chat_id) REFERENCES channels(chat_id),
                UNIQUE(chat_id, message_id)
            )
        """)

        # FTS5 full-text search index
        cur.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
                text,
                sender_name,
                content='messages',
                content_rowid='id',
                tokenize='unicode61 remove_diacritics 2'
            )
        """)

        # Triggers to keep FTS index in sync
        cur.execute("""
            CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
                INSERT INTO messages_fts(rowid, text, sender_name)
                VALUES (new.id, new.text, new.sender_name);
            END
        """)
        cur.execute("""
            CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
                INSERT INTO messages_fts(messages_fts, rowid, text, sender_name)
                VALUES ('delete', old.id, old.text, old.sender_name);
            END
        """)
        cur.execute("""
            CREATE TRIGGER IF NOT EXISTS messages_au AFTER UPDATE ON messages BEGIN
                INSERT INTO messages_fts(messages_fts, rowid, text, sender_name)
                VALUES ('delete', old.id, old.text, old.sender_name);
                INSERT INTO messages_fts(rowid, text, sender_name)
                VALUES (new.id, new.text, new.sender_name);
            END
        """)

        # Search analytics
        cur.execute("""
            CREATE TABLE IF NOT EXISTS search_log (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id         INTEGER NOT NULL,
                query           TEXT NOT NULL,
                result_count    INTEGER NOT NULL DEFAULT 0,
                searched_at     TEXT NOT NULL DEFAULT (datetime('now'))
            )
        """)

        # User rate limiting
        cur.execute("""
            CREATE TABLE IF NOT EXISTS rate_limits (
                user_id         INTEGER PRIMARY KEY,
                request_count   INTEGER NOT NULL DEFAULT 0,
                window_start    TEXT NOT NULL DEFAULT (datetime('now'))
            )
        """)

        cur.execute("""
            CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id)
        """)
        cur.execute("""
            CREATE INDEX IF NOT EXISTS idx_messages_date ON messages(date DESC)
        """)

        self.conn.commit()

    # ── Channel Management ──────────────────────────────────────────

    def add_channel(self, chat_id: int, title: str, username: str | None,
                    chat_type: str, added_by: int) -> bool:
        """Register a channel/group for indexing. Returns True if new."""
        try:
            self.conn.execute(
                """INSERT INTO channels (chat_id, title, username, chat_type, added_by)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(chat_id) DO UPDATE SET
                       title = excluded.title,
                       username = excluded.username,
                       is_active = 1""",
                (chat_id, title, username, chat_type, added_by),
            )
            self.conn.commit()
            return True
        except Exception as e:
            logger.error("Failed to add channel %s: %s", chat_id, e)
            return False

    def remove_channel(self, chat_id: int) -> bool:
        """Deactivate a channel (soft delete). Returns True if existed."""
        cur = self.conn.execute(
            "UPDATE channels SET is_active = 0 WHERE chat_id = ?", (chat_id,)
        )
        self.conn.commit()
        return cur.rowcount > 0

    def get_channels(self, active_only: bool = True) -> list[dict]:
        """Get all tracked channels."""
        query = "SELECT * FROM channels"
        if active_only:
            query += " WHERE is_active = 1"
        query += " ORDER BY title"
        rows = self.conn.execute(query).fetchall()
        return [dict(r) for r in rows]

    def is_channel_tracked(self, chat_id: int) -> bool:
        """Check if a channel is actively tracked."""
        row = self.conn.execute(
            "SELECT 1 FROM channels WHERE chat_id = ? AND is_active = 1", (chat_id,)
        ).fetchone()
        return row is not None

    # ── Message Indexing ────────────────────────────────────────────

    def index_message(self, chat_id: int, message_id: int, sender_name: str | None,
                      text: str, date: datetime) -> bool:
        """Index a single message. Returns True if successfully stored."""
        if not text or not text.strip():
            return False
        try:
            self.conn.execute(
                """INSERT OR IGNORE INTO messages (chat_id, message_id, sender_name, text, date)
                   VALUES (?, ?, ?, ?, ?)""",
                (chat_id, message_id, sender_name, text.strip(), date.isoformat()),
            )
            self.conn.execute(
                "UPDATE channels SET message_count = message_count + 1 WHERE chat_id = ?",
                (chat_id,),
            )
            self.conn.commit()
            return True
        except Exception as e:
            logger.error("Failed to index message %s/%s: %s", chat_id, message_id, e)
            return False

    # ── Full-Text Search ────────────────────────────────────────────

    def search(self, query: str, limit: int = 10, offset: int = 0,
               chat_id: int | None = None) -> list[dict]:
        """
        Full-text search across indexed messages using BM25 ranking.
        
        Args:
            query: Search query string
            limit: Max results to return
            offset: Pagination offset
            chat_id: Optional filter to search within a specific channel
            
        Returns:
            List of matching messages with relevance scores
        """
        sanitized = self._sanitize_query(query)
        if not sanitized:
            return []

        if chat_id:
            sql = """
                SELECT m.*, c.title AS channel_title, c.username AS channel_username,
                       bm25(messages_fts, 10.0, 2.0) AS rank
                FROM messages_fts
                JOIN messages m ON m.id = messages_fts.rowid
                JOIN channels c ON c.chat_id = m.chat_id
                WHERE messages_fts MATCH ?
                  AND m.chat_id = ?
                  AND c.is_active = 1
                ORDER BY rank
                LIMIT ? OFFSET ?
            """
            rows = self.conn.execute(sql, (sanitized, chat_id, limit, offset)).fetchall()
        else:
            sql = """
                SELECT m.*, c.title AS channel_title, c.username AS channel_username,
                       bm25(messages_fts, 10.0, 2.0) AS rank
                FROM messages_fts
                JOIN messages m ON m.id = messages_fts.rowid
                JOIN channels c ON c.chat_id = m.chat_id
                WHERE messages_fts MATCH ?
                  AND c.is_active = 1
                ORDER BY rank
                LIMIT ? OFFSET ?
            """
            rows = self.conn.execute(sql, (sanitized, limit, offset)).fetchall()

        return [dict(r) for r in rows]

    def search_count(self, query: str, chat_id: int | None = None) -> int:
        """Count total results for a search query (for pagination)."""
        sanitized = self._sanitize_query(query)
        if not sanitized:
            return 0

        if chat_id:
            sql = """
                SELECT COUNT(*) FROM messages_fts
                JOIN messages m ON m.id = messages_fts.rowid
                JOIN channels c ON c.chat_id = m.chat_id
                WHERE messages_fts MATCH ?
                  AND m.chat_id = ?
                  AND c.is_active = 1
            """
            row = self.conn.execute(sql, (sanitized, chat_id)).fetchone()
        else:
            sql = """
                SELECT COUNT(*) FROM messages_fts
                JOIN messages m ON m.id = messages_fts.rowid
                JOIN channels c ON c.chat_id = m.chat_id
                WHERE messages_fts MATCH ?
                  AND c.is_active = 1
            """
            row = self.conn.execute(sql, (sanitized,)).fetchone()

        return row[0] if row else 0

    def _sanitize_query(self, query: str) -> str:
        """Sanitize a search query for FTS5 safety."""
        import re
        query = query.strip()
        if not query:
            return ""
        # Remove FTS5 special operators to prevent injection
        query = re.sub(r'[\"*(){}[\]^~\\]', " ", query)
        query = re.sub(r"\s+", " ", query).strip()
        if not query:
            return ""
        # Convert each word to a prefix match for partial matching
        words = query.split()
        tokens = [f'"{word}"*' for word in words if word]
        return " ".join(tokens)

    # ── Analytics ───────────────────────────────────────────────────

    def log_search(self, user_id: int, query: str, result_count: int) -> None:
        """Log a search for analytics."""
        self.conn.execute(
            "INSERT INTO search_log (user_id, query, result_count) VALUES (?, ?, ?)",
            (user_id, query, result_count),
        )
        self.conn.commit()

    def get_stats(self) -> dict:
        """Get overall database statistics."""
        stats = {}
        stats["channels"] = self.conn.execute(
            "SELECT COUNT(*) FROM channels WHERE is_active = 1"
        ).fetchone()[0]
        stats["messages"] = self.conn.execute(
            "SELECT COUNT(*) FROM messages"
        ).fetchone()[0]
        stats["searches"] = self.conn.execute(
            "SELECT COUNT(*) FROM search_log"
        ).fetchone()[0]
        stats["unique_users"] = self.conn.execute(
            "SELECT COUNT(DISTINCT user_id) FROM search_log"
        ).fetchone()[0]

        # Top searched queries
        rows = self.conn.execute(
            """SELECT query, COUNT(*) as cnt FROM search_log
               GROUP BY query ORDER BY cnt DESC LIMIT 5"""
        ).fetchall()
        stats["top_queries"] = [{"query": r["query"], "count": r["cnt"]} for r in rows]

        return stats

    # ── Rate Limiting ───────────────────────────────────────────────

    def check_rate_limit(self, user_id: int, max_requests: int) -> bool:
        """
        Check if user is within rate limit. Returns True if allowed.
        Uses a 60-second sliding window.
        """
        now = datetime.now(timezone.utc).isoformat()
        row = self.conn.execute(
            "SELECT request_count, window_start FROM rate_limits WHERE user_id = ?",
            (user_id,),
        ).fetchone()

        if row is None:
            self.conn.execute(
                "INSERT INTO rate_limits (user_id, request_count, window_start) VALUES (?, 1, ?)",
                (user_id, now),
            )
            self.conn.commit()
            return True

        window_start = datetime.fromisoformat(row["window_start"])
        current = datetime.fromisoformat(now)

        # Reset window if over 60 seconds
        if (current - window_start).total_seconds() > 60:
            self.conn.execute(
                "UPDATE rate_limits SET request_count = 1, window_start = ? WHERE user_id = ?",
                (now, user_id),
            )
            self.conn.commit()
            return True

        if row["request_count"] >= max_requests:
            return False

        self.conn.execute(
            "UPDATE rate_limits SET request_count = request_count + 1 WHERE user_id = ?",
            (user_id,),
        )
        self.conn.commit()
        return True
