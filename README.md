# TelegramSearch 🔍

A search engine for Telegram. Index messages from public channels and groups, then search across all of them instantly — via commands, inline queries, or (eventually) a web interface.

## What It Does

- **Auto-indexes** messages from any public channel or group where the bot is an admin
- **Full-text search** with BM25 relevance ranking (powered by SQLite FTS5)
- **Inline search** — type `@YourBot query` in any chat to search without switching
- **Pagination** — browse through results with prev/next buttons
- **Rate limiting** — protects against abuse
- **Search analytics** — track popular queries and usage patterns
- **Zero infrastructure** — SQLite handles everything, no external services needed

## Quick Start

### 1. Create Your Bot

1. Open Telegram and message [@BotFather](https://t.me/BotFather)
2. Send `/newbot` and follow the prompts
3. Copy the bot token you receive
4. Send `/setinline` to BotFather, select your bot, and set a placeholder (e.g., "Search messages...")
5. Send `/setprivacy` to BotFather, select your bot, and choose **Disable** (so the bot can see group messages)

### 2. Install & Configure

```bash
git clone https://github.com/YOUR_USERNAME/telegram-search-bot.git
cd telegram-search-bot
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` and add your bot token:

```
BOT_TOKEN=your_bot_token_here
ADMIN_IDS=your_telegram_user_id
```

> **Tip:** To find your Telegram user ID, message [@userinfobot](https://t.me/userinfobot)

### 3. Run

```bash
python run.py
```

Or as a module:

```bash
python -m telegramsearch
```

### 4. Add to Channels/Groups

Add the bot as an **administrator** to any public channel or group. It will:
1. Auto-register the channel
2. Send a confirmation message (in groups)
3. Start indexing all new messages

## Commands

| Command | Description |
|---------|-------------|
| `/start` | Welcome message and overview |
| `/search <query>` | Search across all indexed messages |
| `/channels` | List all tracked channels |
| `/stats` | View search statistics (admin only) |
| `/help` | Detailed help and usage guide |

### Search Tips

- **Basic:** `/search artificial intelligence`
- **Multi-word:** `/search machine learning healthcare`
- **Inline:** Type `@YourBotUsername query` in any chat

## Architecture

```
┌──────────────────────────────────────────────┐
│                  Telegram API                 │
└──────────┬───────────────────────┬───────────┘
           │                       │
    ┌──────▼──────┐         ┌──────▼──────┐
    │  Indexer     │         │  Search     │
    │  (listener)  │         │  (handler)  │
    └──────┬──────┘         └──────┬──────┘
           │                       │
    ┌──────▼───────────────────────▼──────┐
    │         SQLite + FTS5               │
    │  ┌─────────┐  ┌─────────────────┐   │
    │  │messages  │  │messages_fts     │   │
    │  │channels  │  │(BM25 ranking)   │   │
    │  │search_log│  │                 │   │
    │  └─────────┘  └─────────────────┘   │
    └─────────────────────────────────────┘
```

- **Indexer**: Listens for `message` and `channel_post` updates, stores text in SQLite
- **Search**: Queries the FTS5 virtual table with BM25 relevance scoring
- **Auto-registration**: `my_chat_member` handler detects when the bot is added/removed

## Configuration

All settings via environment variables (or `.env` file):

| Variable | Default | Description |
|----------|---------|-------------|
| `BOT_TOKEN` | (required) | Telegram bot token from BotFather |
| `DB_PATH` | `telegramsearch.db` | SQLite database file path |
| `MAX_RESULTS` | `10` | Results per search page |
| `RATE_LIMIT` | `10` | Max searches per user per minute |
| `ADMIN_IDS` | (empty) | Comma-separated admin user IDs |
| `LOG_LEVEL` | `INFO` | Logging verbosity |

## Testing

```bash
pip install pytest
python -m pytest tests/ -v
```

## Deployment

### Systemd (Linux VPS)

Create `/etc/systemd/system/telegramsearch.service`:

```ini
[Unit]
Description=TelegramSearch Bot
After=network.target

[Service]
Type=simple
User=youruser
WorkingDirectory=/path/to/telegram-search-bot
EnvironmentFile=/path/to/telegram-search-bot/.env
ExecStart=/usr/bin/python3 run.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable telegramsearch
sudo systemctl start telegramsearch
```

### Docker

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "run.py"]
```

```bash
docker build -t telegramsearch .
docker run -d --env-file .env -v ./data:/app/data telegramsearch
```

## Growth Roadmap

### Phase 1 — Bot MVP (you are here)
- [x] Core bot with polling
- [x] Auto-index messages from channels/groups
- [x] FTS5 search with BM25 ranking
- [x] Inline search support
- [x] Rate limiting and analytics
- [ ] Deploy to a VPS

### Phase 2 — Scale & Features
- [ ] **Webhook mode** for production (replace polling)
- [ ] **Media indexing** — extract text from images (OCR), documents, captions
- [ ] **Semantic search** — add vector embeddings for meaning-based search
- [ ] **Channel discovery** — let users browse/discover popular indexed channels
- [ ] **Saved searches** — users can save queries and get notified on new matches
- [ ] **Search filters** — by date range, channel, media type, sender

### Phase 3 — Web Interface
- [ ] **Web app** (Next.js or Vue) — full search UI outside Telegram
- [ ] **Telegram Mini App** — embedded web UI inside Telegram
- [ ] **API** — REST/GraphQL endpoint for developers to query the index
- [ ] **User accounts** — save preferences, search history

### Phase 4 — Monetization
- [ ] **Freemium model** — free tier (X searches/day), paid for unlimited + advanced features
- [ ] **Channel analytics** — sell insights to channel owners (engagement, trends)
- [ ] **Sponsored results** — channels pay for priority placement
- [ ] **API access** — tiered pricing for developers
- [ ] **White-label** — let businesses run their own instance for internal Telegram search

### Phase 5 — Platform
- [ ] **Multi-language NLP** — language detection, translated search
- [ ] **Topic clustering** — auto-categorize messages into topics
- [ ] **Trend detection** — surface emerging topics across channels
- [ ] **Chrome extension** — search Telegram from your browser
- [ ] **Telegram Bot Store** presence and marketing

## License

MIT

## Contributing

PRs welcome. Open an issue first for major changes.
