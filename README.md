# All In kit

Everything you need to build and test a bot for All In, Friday 11 December 2026 at Central Tech, Liverpool.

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
- Your standing is your average points per table, over many tables.

## How your bot runs on the night

- Each decision gets 1ms of the server's computing time. A slower one folds, or checks when that's free.
- Your bot gets 1 second to start at each table. Build big tables beforehand and ship them as files next to your bot.
- It can import the standard library, `allin` and `numpy`, nothing else.
- If it crashes, it restarts for the next hand with its memory gone. Three crashes and it folds for the rest of that table.

`allin play` holds your bot to the same 1ms on your machine, timed by the clock, so a few timeouts on a busy laptop are normal. The server times computing only, but may be slower, so leave room.

## Submitting

Use your private link from our emails. Set your bot's name there before the night. Uploads open at 4:30pm. Upload a `.py`, or a zip of up to 4MB with `bot.py` at the top. Each upload is checked, and your newest one that passes plays practice tables against the other teams until 6pm, when it's locked in for the final.

## The twist

At 4:20pm on the night we reveal a twist that changes the game. Run `git pull` in this folder to get it. If git refuses, clone the kit again into a new folder and copy your bot across.

---

This kit belongs to Kernl Digital. You can use it to build and enter a bot for All In.
