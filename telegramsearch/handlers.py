"""Telegram bot command and message handlers."""

import logging
from datetime import datetime, timezone
from html import escape

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from telegram.constants import ParseMode, ChatType

from .database import Database
from .config import Config

logger = logging.getLogger(__name__)

# ── Constants ───────────────────────────────────────────────────────

WELCOME_TEXT = """
🔍 <b>TelegramSearch</b> — Search engine for Telegram

I index messages from public channels and groups, then let you search across all of them instantly.

<b>Commands:</b>
/search &lt;query&gt; — Search indexed messages
/channels — List tracked channels
/stats — View search statistics
/help — Show this help message

<b>For channel/group admins:</b>
Add me to your channel or group as an admin, and I'll start indexing messages automatically.

<b>Inline search:</b>
Type <code>@{bot_username} your query</code> in any chat to search inline.
""".strip()

HELP_TEXT = """
🔍 <b>TelegramSearch Help</b>

<b>Searching:</b>
• <code>/search artificial intelligence</code> — Basic search
• <code>/search "exact phrase"</code> — Phrase search
• <code>/search crypto OR blockchain</code> — OR search
• Type <code>@{bot_username} query</code> in any chat for inline results

<b>Navigation:</b>
• Use ◀ ▶ buttons to page through results
• Each result links back to the original message

<b>Adding channels:</b>
1. Add this bot as an admin to your channel/group
2. I'll confirm and start indexing new messages
3. Past messages are not retroactively indexed (Telegram API limitation)

<b>Privacy:</b>
• Only messages from public channels/groups are indexed
• No private messages or DMs are ever stored
• Channel admins can remove the bot to stop indexing
""".strip()


def _snippet(text: str, max_len: int = 200) -> str:
    """Create a text snippet, HTML-escaped and truncated."""
    text = escape(text)
    if len(text) <= max_len:
        return text
    return text[:max_len].rsplit(" ", 1)[0] + "…"


def _build_message_link(chat_username: str | None, chat_id: int, message_id: int) -> str | None:
    """Build a link to the original Telegram message."""
    if chat_username:
        return f"https://t.me/{chat_username}/{message_id}"
    # For private supergroups, use the numeric ID format
    # Strip the -100 prefix for the link
    str_id = str(chat_id)
    if str_id.startswith("-100"):
        return f"https://t.me/c/{str_id[4:]}/{message_id}"
    return None


def _format_results(results: list[dict], query: str, page: int, total: int,
                    per_page: int) -> str:
    """Format search results as an HTML message."""
    if not results:
        return f"🔍 No results found for <b>{escape(query)}</b>"

    total_pages = (total + per_page - 1) // per_page
    lines = [f"🔍 Results for <b>{escape(query)}</b> (page {page}/{total_pages}, {total} total)\n"]

    for i, r in enumerate(results, start=(page - 1) * per_page + 1):
        channel = escape(r.get("channel_title", "Unknown"))
        snippet = _snippet(r["text"])
        link = _build_message_link(
            r.get("channel_username"), r["chat_id"], r["message_id"]
        )

        date_str = ""
        try:
            dt = datetime.fromisoformat(r["date"])
            date_str = dt.strftime("%b %d, %Y")
        except (ValueError, KeyError):
            pass

        lines.append(f"<b>{i}.</b> [{channel}]")
        if date_str:
            lines.append(f"   📅 {date_str}")
        lines.append(f"   {snippet}")
        if link:
            lines.append(f'   <a href="{link}">→ View original</a>')
        lines.append("")

    return "\n".join(lines)


def _pagination_keyboard(query: str, page: int, total: int, per_page: int) -> InlineKeyboardMarkup | None:
    """Build pagination inline keyboard."""
    total_pages = (total + per_page - 1) // per_page
    if total_pages <= 1:
        return None

    buttons = []
    if page > 1:
        buttons.append(
            InlineKeyboardButton("◀ Prev", callback_data=f"search:{page - 1}:{query[:50]}")
        )
    if page < total_pages:
        buttons.append(
            InlineKeyboardButton("Next ▶", callback_data=f"search:{page + 1}:{query[:50]}")
        )

    return InlineKeyboardMarkup([buttons]) if buttons else None


# ── Command Handlers ────────────────────────────────────────────────

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start command."""
    db: Database = context.bot_data["db"]
    config: Config = context.bot_data["config"]
    bot_username = (await context.bot.get_me()).username or "TelegramSearchBot"
    text = WELCOME_TEXT.format(bot_username=bot_username)
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /help command."""
    bot_username = (await context.bot.get_me()).username or "TelegramSearchBot"
    text = HELP_TEXT.format(bot_username=bot_username)
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


async def search_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /search <query> command."""
    db: Database = context.bot_data["db"]
    config: Config = context.bot_data["config"]

    if not context.args:
        await update.message.reply_text(
            "Usage: <code>/search your query here</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    user_id = update.effective_user.id

    # Rate limit check
    if not db.check_rate_limit(user_id, config.rate_limit):
        await update.message.reply_text("⏳ Rate limit reached. Please wait a moment.")
        return

    query = " ".join(context.args)
    per_page = config.max_results
    total = db.search_count(query)
    results = db.search(query, limit=per_page, offset=0)

    # Log the search
    db.log_search(user_id, query, total)

    text = _format_results(results, query, page=1, total=total, per_page=per_page)
    keyboard = _pagination_keyboard(query, page=1, total=total, per_page=per_page)

    await update.message.reply_text(
        text, parse_mode=ParseMode.HTML, reply_markup=keyboard,
        disable_web_page_preview=True,
    )


async def pagination_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle pagination button presses."""
    query_obj = update.callback_query
    await query_obj.answer()

    db: Database = context.bot_data["db"]
    config: Config = context.bot_data["config"]

    data = query_obj.data
    if not data or not data.startswith("search:"):
        return

    parts = data.split(":", 2)
    if len(parts) < 3:
        return

    page = int(parts[1])
    query = parts[2]
    per_page = config.max_results
    offset = (page - 1) * per_page

    total = db.search_count(query)
    results = db.search(query, limit=per_page, offset=offset)

    text = _format_results(results, query, page=page, total=total, per_page=per_page)
    keyboard = _pagination_keyboard(query, page=page, total=total, per_page=per_page)

    await query_obj.edit_message_text(
        text, parse_mode=ParseMode.HTML, reply_markup=keyboard,
        disable_web_page_preview=True,
    )


async def channels_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /channels command — list tracked channels."""
    db: Database = context.bot_data["db"]
    channels = db.get_channels()

    if not channels:
        await update.message.reply_text(
            "📡 No channels tracked yet.\n\nAdd me as an admin to a public channel or group to start indexing."
        )
        return

    lines = ["📡 <b>Tracked Channels</b>\n"]
    for ch in channels:
        name = escape(ch["title"])
        count = ch["message_count"]
        ch_type = "📢" if ch["chat_type"] == "channel" else "👥"
        username_part = f" (@{ch['username']})" if ch.get("username") else ""
        lines.append(f"{ch_type} <b>{name}</b>{username_part} — {count:,} messages")

    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /stats command."""
    db: Database = context.bot_data["db"]
    config: Config = context.bot_data["config"]
    user_id = update.effective_user.id

    # Only admins can see full stats
    if config.admin_ids and user_id not in config.admin_ids:
        await update.message.reply_text("🔒 Stats are available to bot admins only.")
        return

    stats = db.get_stats()
    lines = [
        "📊 <b>TelegramSearch Stats</b>\n",
        f"📡 Channels tracked: <b>{stats['channels']}</b>",
        f"💬 Messages indexed: <b>{stats['messages']:,}</b>",
        f"🔍 Total searches: <b>{stats['searches']:,}</b>",
        f"👤 Unique searchers: <b>{stats['unique_users']:,}</b>",
    ]

    if stats["top_queries"]:
        lines.append("\n<b>Top queries:</b>")
        for tq in stats["top_queries"]:
            lines.append(f"  • {escape(tq['query'])} ({tq['count']}x)")

    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


# ── Message Indexing Handler ────────────────────────────────────────

async def index_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Index incoming messages from tracked channels/groups."""
    db: Database = context.bot_data["db"]
    message = update.effective_message

    if not message or not message.text:
        return

    chat = update.effective_chat
    if not chat:
        return

    # Only index from groups/supergroups/channels
    if chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP, ChatType.CHANNEL):
        return

    # Only index if channel is tracked
    if not db.is_channel_tracked(chat.id):
        return

    sender_name = None
    if message.from_user:
        sender_name = message.from_user.full_name
    elif message.sender_chat:
        sender_name = message.sender_chat.title

    date = message.date or datetime.now(timezone.utc)

    db.index_message(
        chat_id=chat.id,
        message_id=message.message_id,
        sender_name=sender_name,
        text=message.text,
        date=date,
    )
    logger.debug("Indexed message %s/%s", chat.id, message.message_id)


# ── Auto-Registration on Bot Added ─────────────────────────────────

async def on_my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Auto-register channel/group when bot is added as admin."""
    db: Database = context.bot_data["db"]
    member_update = update.my_chat_member

    if not member_update:
        return

    chat = member_update.chat
    new_status = member_update.new_chat_member.status
    old_status = member_update.old_chat_member.status

    # Bot was added or promoted to admin
    if new_status in ("administrator", "member"):
        added_by = member_update.from_user.id if member_update.from_user else 0

        chat_type = "channel" if chat.type == ChatType.CHANNEL else "group"
        db.add_channel(
            chat_id=chat.id,
            title=chat.title or "Unknown",
            username=chat.username,
            chat_type=chat_type,
            added_by=added_by,
        )
        logger.info("Auto-registered %s: %s (%s)", chat_type, chat.title, chat.id)

        # Try to send confirmation (won't work in channels where bot can't send)
        try:
            if chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
                await context.bot.send_message(
                    chat.id,
                    f"✅ <b>TelegramSearch</b> is now indexing this {chat_type}.\n"
                    f"New messages will be searchable.",
                    parse_mode=ParseMode.HTML,
                )
        except Exception:
            pass  # Can't send to channel — that's fine

    # Bot was removed or demoted
    elif new_status in ("left", "kicked") and old_status in ("administrator", "member"):
        db.remove_channel(chat.id)
        logger.info("Removed channel: %s (%s)", chat.title, chat.id)


# ── Inline Query Handler ───────────────────────────────────────────

async def inline_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle inline search queries (@bot query)."""
    from telegram import InlineQueryResultArticle, InputTextMessageContent

    db: Database = context.bot_data["db"]
    config: Config = context.bot_data["config"]
    query_obj = update.inline_query

    if not query_obj:
        return

    query = query_obj.query.strip()
    if not query or len(query) < 2:
        return

    user_id = query_obj.from_user.id

    # Rate limit
    if not db.check_rate_limit(user_id, config.rate_limit):
        return

    results = db.search(query, limit=5)
    db.log_search(user_id, query, len(results))

    inline_results = []
    for i, r in enumerate(results):
        channel = r.get("channel_title", "Unknown")
        snippet = _snippet(r["text"], max_len=150)
        link = _build_message_link(
            r.get("channel_username"), r["chat_id"], r["message_id"]
        )

        full_text = f"📢 <b>{escape(channel)}</b>\n\n{escape(r['text'][:500])}"
        if link:
            full_text += f'\n\n<a href="{link}">→ View original</a>'

        inline_results.append(
            InlineQueryResultArticle(
                id=str(i),
                title=f"{channel}: {r['text'][:80]}",
                description=snippet,
                input_message_content=InputTextMessageContent(
                    full_text, parse_mode=ParseMode.HTML, disable_web_page_preview=True,
                ),
            )
        )

    await query_obj.answer(inline_results, cache_time=60)
