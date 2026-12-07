#!/usr/bin/env python3
"""Entry: python -m companion_agent.telegram_bot

Requires TELEGRAM_BOT_TOKEN. Optional LLM_*/SOFIA_CLOUD_* for richer PersonaReply.
Set COMPANION_DEMO_FAST=1 (default) for short presence delays during demos.
"""
from __future__ import annotations

import os
import sys


def main():
    # Ensure package imports work when launched as script path
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)

    from companion_agent.channel_telegram import TelegramBot, TelegramError

    try:
        bot = TelegramBot()
    except TelegramError as e:
        print(f"error: {e}", file=sys.stderr)
        print(
            "export TELEGRAM_BOT_TOKEN=... from @BotFather",
            file=sys.stderr,
        )
        sys.exit(1)
    print(
        f"[telegram_bot] demo_fast={os.environ.get('COMPANION_DEMO_FAST', '1')} "
        f"max_delay={os.environ.get('COMPANION_MAX_DELAY_S', '120')}"
    )
    bot.run_forever()


if __name__ == "__main__":
    main()
