# All In kit

Everything you need to build and test a bot for All In, Friday 11 December 2026 at Central Tech, Liverpool.

The full game rules, with every limit and the margin to leave under it, are in [RULES.md](RULES.md). If you build with a coding agent, point it there first.

## Set up (do this before the night)

1. Install uv: `curl -LsSf https://astral.sh/uv/install.sh | sh` on macOS or Linux, or `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"` on Windows. uv fetches Python 3.11 or later for you if you don't have it.
2. Get the kit:

   ```sh
   git clone https://github.com/KernlDigital/all-in-kit
   cd all-in-kit
   ```

3. Play the starter bot against the house bots:

   ```sh
   uv run allin play examples/starter_bot.py
   ```

If you see a table of points, you're ready.

## Write a bot

Copy `examples/starter_bot.py` to a file of your own, such as `my_bot.py`, to start. Don't edit or commit the kit's files, so `git pull` works on the night. A bot is one class with an `act(state)` method that returns an action. Everything it can see and do is listed at the top of the starter. `allin.cards` has helpers for hand strength.

Test it:

```sh
uv run allin play my_bot.py                                         # 100 tables against the house bots
uv run allin play my_bot.py --against tag,examples/starter_bot.py   # pick the opponents
uv run allin play my_bot.py --show 1                                # print every hand of table 1
```

The house bots are `tag` (tight-aggressive), `caller` (calls everything) and `random`.

## The game

- No-limit Texas hold'em, 6 bots to a table, 2,000 chips each.
- Blinds start at 10/20 and go up every 25 hands: 15/30, 25/50, 50/100, 75/150, 100/200, 150/300, then 200/400.
- A table ends when one bot has every chip, or after 200 hands.
- Points go by finishing place: 40, 25, 15, 10, 6 and 4. Bots still in at hand 200 share the places left by ICM on their stacks.
- Your standing is your average points per table, over many tables. Ties go to the team with more 1st places, then more 2nd places.

## How your bot runs on the night

- Each decision gets 1ms of the server's computing time. A slower one folds, or checks when that's free.
- Your bot gets 1 second to start at each table. Build big tables beforehand and ship them as files next to your bot.
- It can import the standard library, `numpy`, and the kit's `allin.bot`, `allin.cards` and `allin.house`, nothing else.
- It has 256MB of memory. It can't reach the network, start processes or write files.
- If it crashes, it restarts for the next hand with its memory gone. Three crashes and it folds for the rest of that table.

`allin play` holds your bot to the same 1ms on your machine, timed by the clock, so a few timeouts on a busy laptop are normal. The server times computing only, but may be slower, and reading the game state uses some of your 1ms, so aim to spend under 0.5ms deciding.

A reply that isn't legal is fixed where it can be: a raise outside the allowed range is moved into it, a raise when raising isn't allowed becomes a call, and folding when checking is free becomes a check. Checking facing a bet, or returning anything but an `Action`, folds (or checks when that's free).

## Submitting

Uploads open when we release the twist, at about 4:30pm after the welcome talk, and we email you your private link then. Name your bot there. Upload a `.py`, or a zip with `bot.py` at the top, up to 4MB unzipped. Uploads close 90 minutes after they open, and your page counts down. **Use again** on an earlier upload makes it your newest.

Each upload is checked before it plays: a scan of its code for imports and calls the server blocks, a start, five tricky turns (when it can't raise, when calling puts it all in, a free check as the big blind, heads-up, and the top blind level), then 60 test hands against the house bots, each from full 2,000 stacks. It fails on a crash, a reply that isn't an `Action`, or timeouts on more than 1 move in 10. Your page shows each stage as it runs, and the traceback if it fails.

Your newest upload that passes plays practice tables against the other teams until the deadline. It's ranked on the board after 12 tables, so a new upload starts again from zero. Your page shows its tables and hands. The public board freezes 30 minutes before the deadline. Practice doesn't count towards the main event or the final.

## The main event and the final

At the deadline your newest upload that passed is locked in, and the server plays about 10,000 games. Every team plays the main event, and its top 12 play the final. The final decides 1st to 12th, and the main event decides the rest. Prizes are £320, £128 and £64.

## The twist: lowball

The lowest hand wins. If you haven't yet, run `git pull` in your kit folder to get it. If git refuses, clone the kit again into a new folder and copy your bot across.

- Aces are low, and straights and flushes don't count, so A-2-3-4-5 is the best hand.
- Any pair is worse than any hand without one. Ties split the pot.
- Everything else is the same: the deal, the betting, the blinds and the points.
- `allin.cards.low_rank(cards)` scores the best five of your cards as a low hand, and the lower score wins. The starter bot and the house bots play lowball now.

## Help

Stuck on the night? Come and talk to Ollie.

---

This kit belongs to Kernl Digital. You can use it to build and enter a bot for All In.
