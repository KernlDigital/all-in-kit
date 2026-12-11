# For coding agents

This folder is the kit for All In, a poker bot tournament. Before you write or change a bot, read RULES.md in full. It has the game (lowball hold'em), the scoring, and every limit the server holds a bot to, with the margin to leave under each.

- Write the bot in its own file, such as `my_bot.py`. Don't edit the kit's files, so `git pull` keeps working.
- Import only the standard library, numpy, `allin.bot`, `allin.cards` and `allin.house`. The rest of `allin` and PokerKit work locally but aren't on the server (RULES.md 7.1 and 7.2).
- Test with `uv run allin play my_bot.py`, and keep every move under 0.5ms.
