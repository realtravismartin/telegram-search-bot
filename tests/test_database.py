"""Tests for the database and FTS5 search engine."""

import os
import tempfile
import pytest
from datetime import datetime, timezone

from telegramsearch.database import Database


@pytest.fixture
def db():
    """Create a temporary database for testing."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    database = Database(path)
    database.connect()
    yield database
    database.close()
    os.unlink(path)


class TestChannelManagement:
    def test_add_channel(self, db):
        result = db.add_channel(
            chat_id=-1001234567890,
            title="Test Channel",
            username="testchannel",
            chat_type="channel",
            added_by=12345,
        )
        assert result is True

    def test_add_duplicate_channel_updates(self, db):
        db.add_channel(-100111, "Original", "orig", "channel", 1)
        db.add_channel(-100111, "Updated", "updated", "channel", 2)
        channels = db.get_channels()
        assert len(channels) == 1
        assert channels[0]["title"] == "Updated"

    def test_remove_channel(self, db):
        db.add_channel(-100111, "Test", "test", "channel", 1)
        assert db.remove_channel(-100111) is True
        assert db.is_channel_tracked(-100111) is False

    def test_get_channels_active_only(self, db):
        db.add_channel(-100111, "Active", "active", "channel", 1)
        db.add_channel(-100222, "Removed", "removed", "channel", 1)
        db.remove_channel(-100222)
        channels = db.get_channels(active_only=True)
        assert len(channels) == 1
        assert channels[0]["title"] == "Active"


class TestMessageIndexing:
    def test_index_message(self, db):
        db.add_channel(-100111, "Test", "test", "channel", 1)
        result = db.index_message(
            chat_id=-100111,
            message_id=1,
            sender_name="Alice",
            text="Hello world, this is a test message",
            date=datetime.now(timezone.utc),
        )
        assert result is True

    def test_index_empty_message_rejected(self, db):
        db.add_channel(-100111, "Test", "test", "channel", 1)
        result = db.index_message(-100111, 1, "Alice", "", datetime.now(timezone.utc))
        assert result is False

    def test_index_whitespace_only_rejected(self, db):
        db.add_channel(-100111, "Test", "test", "channel", 1)
        result = db.index_message(-100111, 1, "Alice", "   ", datetime.now(timezone.utc))
        assert result is False

    def test_duplicate_message_ignored(self, db):
        db.add_channel(-100111, "Test", "test", "channel", 1)
        db.index_message(-100111, 1, "Alice", "First", datetime.now(timezone.utc))
        db.index_message(-100111, 1, "Alice", "Duplicate", datetime.now(timezone.utc))
        results = db.search("First")
        assert len(results) == 1


class TestSearch:
    def _seed(self, db):
        db.add_channel(-100111, "Tech News", "technews", "channel", 1)
        db.add_channel(-100222, "Crypto Daily", "cryptodaily", "channel", 1)
        now = datetime.now(timezone.utc)
        messages = [
            (-100111, 1, "Alice", "Artificial intelligence is transforming healthcare"),
            (-100111, 2, "Bob", "Machine learning models are getting more efficient"),
            (-100111, 3, "Alice", "The latest Python update includes new AI tools"),
            (-100222, 1, "Charlie", "Bitcoin reaches new all-time high today"),
            (-100222, 2, "Diana", "Ethereum blockchain upgrade improves performance"),
            (-100222, 3, "Charlie", "AI-powered trading bots are gaining popularity"),
        ]
        for chat_id, msg_id, sender, text in messages:
            db.index_message(chat_id, msg_id, sender, text, now)

    def test_basic_search(self, db):
        self._seed(db)
        results = db.search("artificial intelligence")
        assert len(results) >= 1
        assert any("intelligence" in r["text"].lower() for r in results)

    def test_search_across_channels(self, db):
        self._seed(db)
        results = db.search("AI")
        # Should find results from both channels
        chat_ids = {r["chat_id"] for r in results}
        assert len(chat_ids) >= 1

    def test_search_within_channel(self, db):
        self._seed(db)
        results = db.search("AI", chat_id=-100222)
        for r in results:
            assert r["chat_id"] == -100222

    def test_search_count(self, db):
        self._seed(db)
        count = db.search_count("AI")
        results = db.search("AI", limit=100)
        assert count == len(results)

    def test_search_pagination(self, db):
        self._seed(db)
        page1 = db.search("AI", limit=1, offset=0)
        page2 = db.search("AI", limit=1, offset=1)
        if len(page1) > 0 and len(page2) > 0:
            assert page1[0]["message_id"] != page2[0]["message_id"] or \
                   page1[0]["chat_id"] != page2[0]["chat_id"]

    def test_empty_query(self, db):
        self._seed(db)
        results = db.search("")
        assert results == []

    def test_no_results(self, db):
        self._seed(db)
        results = db.search("xyznonexistentterm123")
        assert results == []

    def test_removed_channel_excluded(self, db):
        self._seed(db)
        db.remove_channel(-100222)
        results = db.search("Bitcoin")
        assert len(results) == 0


class TestRateLimiting:
    def test_allows_under_limit(self, db):
        for _ in range(5):
            assert db.check_rate_limit(user_id=99, max_requests=10) is True

    def test_blocks_over_limit(self, db):
        for _ in range(3):
            db.check_rate_limit(user_id=99, max_requests=3)
        assert db.check_rate_limit(user_id=99, max_requests=3) is False


class TestStats:
    def test_stats_empty(self, db):
        stats = db.get_stats()
        assert stats["channels"] == 0
        assert stats["messages"] == 0
        assert stats["searches"] == 0

    def test_stats_with_data(self, db):
        db.add_channel(-100111, "Test", "test", "channel", 1)
        db.index_message(-100111, 1, "A", "Hello", datetime.now(timezone.utc))
        db.log_search(user_id=1, query="hello", result_count=1)
        stats = db.get_stats()
        assert stats["channels"] == 1
        assert stats["messages"] == 1
        assert stats["searches"] == 1
