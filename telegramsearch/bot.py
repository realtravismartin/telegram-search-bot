"""Main bot application — assembles handlers and runs the polling loop."""

import logging

from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ChatMemberHandler,
    InlineQueryHandler,
    filters,
)

from .config import Config
from .database import Database
from .handlers import (
    start_command,
    help_command,
    search_command,
    channels_command,
    stats_command,
    index_message,
    on_my_chat_member,
    inline_search,
    pagination_callback,
)

logger = logging.getLogger(__name__)


def create_bot(config: Config) -> Application:
    """Build and configure the Telegram bot application."""
    config.validate()

    # Initialize database
    db = Database(config.db_path)
    db.connect()

    # Build application
    app = Application.builder().token(config.bot_token).build()

    # Store shared state
    app.bot_data["db"] = db
    app.bot_data["config"] = config

    # ── Register handlers (order matters) ───────────────────────

    # Commands (DM or group)
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("search", search_command))
    app.add_handler(CommandHandler("channels", channels_command))
    app.add_handler(CommandHandler("stats", stats_command))

    # Pagination callbacks
    app.add_handler(CallbackQueryHandler(pagination_callback, pattern=r"^search:"))

    # Auto-register when bot is added to a channel/group
    app.add_handler(ChatMemberHandler(on_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))

    # Index all text messages from groups/channels
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & (
                filters.ChatType.GROUP |
                filters.ChatType.SUPERGROUP |
                filters.ChatType.CHANNEL
            ),
            index_message,
        )
    )

    # Inline search
    app.add_handler(InlineQueryHandler(inline_search))

    return app


def run_bot() -> None:
    """Load config and start the bot with polling."""
    config = Config.from_env()
    config.validate()

    # Setup logging
    logging.basicConfig(
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        level=getattr(logging, config.log_level.upper(), logging.INFO),
    )

    logger.info("Starting TelegramSearch bot...")

    app = create_bot(config)

    # Run with polling — allowed_updates ensures we receive all needed update types
    app.run_polling(
        allowed_updates=[
            "message",
            "edited_message",
            "channel_post",
            "edited_channel_post",
            "callback_query",
            "inline_query",
            "my_chat_member",
        ],
        drop_pending_updates=True,
    )
