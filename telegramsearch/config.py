"""Configuration management for TelegramSearch."""

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Config:
    """Bot configuration loaded from environment variables."""

    # Telegram Bot token (required)
    bot_token: str = ""

    # Database path
    db_path: str = "telegramsearch.db"

    # Search defaults
    max_results: int = 10
    snippet_length: int = 200

    # Rate limiting (searches per user per minute)
    rate_limit: int = 10

    # Logging level
    log_level: str = "INFO"

    # Admin user IDs (comma-separated in env)
    admin_ids: list[int] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> "Config":
        """Load configuration from environment variables."""
        admin_str = os.getenv("ADMIN_IDS", "")
        admin_ids = [int(x.strip()) for x in admin_str.split(",") if x.strip().isdigit()]

        return cls(
            bot_token=os.getenv("BOT_TOKEN", ""),
            db_path=os.getenv("DB_PATH", "telegramsearch.db"),
            max_results=int(os.getenv("MAX_RESULTS", "10")),
            snippet_length=int(os.getenv("SNIPPET_LENGTH", "200")),
            rate_limit=int(os.getenv("RATE_LIMIT", "10")),
            log_level=os.getenv("LOG_LEVEL", "INFO"),
            admin_ids=admin_ids,
        )

    def validate(self) -> None:
        """Validate required configuration."""
        if not self.bot_token:
            raise ValueError(
                "BOT_TOKEN is required. Set it as an environment variable or in .env"
            )
