#!/usr/bin/env python3
"""Quick-start entry point for TelegramSearch bot."""

from dotenv import load_dotenv

load_dotenv()

from telegramsearch.bot import run_bot

if __name__ == "__main__":
    run_bot()
