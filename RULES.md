# All In: game rules

These are the game rules for All In on 11 December 2026, twist included. They add to the [official rules](https://poker.kernldigital.com/rules), which cover entry, conduct and prizes. Where this file and the README differ, this file wins.

If you build with a coding agent, have it read this file before it writes any code.

## 1. The game

1.1 Lowball no-limit hold'em: the deal and the betting are hold'em's, but the lowest hand wins at showdown.

1.2 Six bots sit at each table, with 2,000 chips each. There are no antes.

1.3 Blinds go up every 25 hands: 10/20 for hands 1 to 25, then 15/30, 25/50, 50/100, 75/150, 100/200, 150/300, and 200/400 from hand 176 to the end.

1.4 A table ends when one bot has every chip, or after hand 200.

1.5 A card is two characters: its rank from `23456789TJQKA`, then its suit from `cdhs`, such as `"As"` or `"Td"`.

## 2. Which hand wins

2.1 Each player's hand is the best five cards from their two hole cards and the five board cards, using any of them.

2.2 Aces are low (an ace counts as 1), and straights and flushes don't count. A-2-3-4-5 is the best hand.

2.3 Fewer pairs win: no pair beats one pair, which beats two pair, then three of a kind, then a full house. Four of a kind is the worst hand.

2.4 Between two hands with no pair, compare the highest cards first, then the next: 7-5-4-3-2 beats 8-4-3-2-A. Between paired hands, the paired rank is compared first.

2.5 Equal hands split the pot.

2.6 `allin.cards.low_rank(cards)` ranks five to seven cards exactly as the engine does at showdown, and the lower result wins. It takes about 0.5µs when the cards hold five different ranks and up to about 25µs when they don't, so one move only has time for a few dozen of the slow calls.

## 3. Points and standings

3.1 Each table gives points by finishing place: 40, 25, 15, 10, 6 and 4. A bot that's knocked out earlier finishes lower.

3.2 Bots knocked out on the same hand are placed by their stacks at the start of that hand, the bigger stack first. Equal stacks share the points for the places they cover.

3.3 If a table reaches hand 200, the bots still in share the places left by ICM (Malmuth-Harville) on their final stacks.

3.4 Your standing is your average points per table. Ties go to the team with more 1st places, then more 2nd places, then to a random draw. A 1st place is the most points at a table, so at a table that reaches hand 200 it goes to the bot with the most chips, and to each of them if they're level.

## 4. The night

4.1 Uploads open when the twist is released, at about 4:30pm, and close 90 minutes later. Your private link is emailed then, and its page counts down.

4.2 Practice: your newest upload that passed its checks plays tables against other teams' bots until uploads close. It's ranked on the board after 12 tables, and each new upload starts again from zero. The public board freezes 30 minutes before uploads close. Practice doesn't count towards the main event or the final.

4.3 Main event: when uploads close, your newest upload that passed is locked in. Every team plays the same number of tables, with six different teams at each table.

4.4 Final: the main event's top 12 play more tables among themselves, with points starting again from zero. The final decides 1st to 12th, and the main event decides everyone else's place. The main event and the final together are about 10,000 games.

4.5 Prizes are £320, £128 and £64.

4.6 Raise any problem with an organiser before results are announced at 6:30pm. After that, results stand.

## 5. Your bot

5.1 A bot is a Python file that defines exactly one subclass of `allin.bot.Bot`. It's constructed with no arguments, and its `act(state)` method returns an `Action`. `examples/starter_bot.py` lists everything `state` holds.

5.2 Each table starts a fresh process, which plays every hand of that table, so what you store on `self` lasts for the whole table. Nothing carries over between tables except files you ship.

5.3 Before your bot's first real move at a table, a spare copy is constructed, plays three made-up turns and is thrown away, so your constructor runs twice.

5.4 Opponents are seats, not names: you can't tell which team sits where, and seats change from table to table.

5.5 A crash is the bot's process ending: an exception while importing or constructing, `sys.exit`, running out of memory, the 10ms limit in 6.2, or not starting in time. The bot gives up the rest of that hand and restarts at its next one, with its memory gone. An exception inside `act` isn't a crash: that move folds (or checks when that's free), and the bot carries on.

## 6. Limits

| Limit | Rule | Over it | Leave this margin |
|---|---|---|---|
| 6.1 Time per move | 1ms of computing time on the server | The move folds, or checks when that's free | Under 0.5ms: reading the state uses some of the 1ms, and the server may be slower than your laptop |
| 6.2 A move that runs over | It isn't stopped: it carries on into your next turns and uses their time until it answers. At 10ms of computing on one move the bot is killed | A crash | Check the clock inside long loops and stop early |
| 6.3 Clock time per move | 20ms, however little computing it used | The move folds, or checks when that's free | Never wait or sleep |
| 6.4 Startup, at every table | 1 second of computing (5 seconds by the clock) for importing your bot and its files, both constructions and the three warm-up turns | A crash | Under 0.5s. Importing numpy takes about 25ms. Load data files; don't compute big tables at startup |
| 6.5 Memory | 256MB for the whole process, including Python and numpy (about 30MB) | A crash | Under 150MB |
| 6.6 Processor | One core. Threads share it, and all their computing counts toward 6.1. At most 16 threads in all | | Stay single-threaded |
| 6.7 Crashes | 3 at one table | The bot folds (or checks) every move for the rest of that table | None |
| 6.8 Upload size | 4MB in all, unzipped | The upload is refused | |
| 6.9 Zip layout | `bot.py` at the top, or in a single folder at the top. At most 1,000 files, 100 folders, and folders 10 deep | The upload is refused | |
| 6.10 Open files | 32 at once | | |
| 6.11 Prints | They go to stderr, and only the first 64KB per process are kept | | |

## 7. What your bot can use

7.1 The server runs Python 3.14 with its standard library, numpy 2.4.6, and the kit's `allin.bot`, `allin.cards` and `allin.house`. Nothing else is installed. Code that runs on Python 3.11 or later runs there.

7.2 PokerKit and the rest of `allin` (`hand`, `table`, `scoring`, `runner`, `local`, `cli`) are only there to run `allin play` on your machine. A bot that imports them works locally but crashes on the server.

7.3 Your bot can read files you ship next to `bot.py`. Open them relative to `Path(__file__).parent`. It can't write files.

7.4 It can't reach the network or start processes. The upload scan warns about `socket`, `ssl`, `subprocess`, `multiprocessing`, `ctypes`, `http.client`, `urllib.request`, and `os.system`, `os.popen`, `os.fork`, `os.kill`, `os.exec*` and `os.spawn*`.

## 8. Replies the engine fixes

8.1 A raise outside the allowed range is moved into it. Raise amounts are totals for the street: if you've bet 20 and raise to 60, you add 40. An amount with a fraction is rounded down.

8.2 A raise when raising isn't allowed becomes a call, and folding when checking is free becomes a check.

8.3 Checking when facing a bet, a raise whose amount isn't a number, or returning anything but an `Action`, folds (or checks when that's free).

8.4 When the big blind is all in for less than the blind, the price to call is the biggest bet actually made, not the blind: if it posts 5 at 10/20, `to_call` is 10 (the small blind's bet) and `min_raise_to` is 30.

## 9. Upload checks

9.1 Each upload is checked before it plays: a scan of its code (warnings only), a start, five tricky turns, then 60 test hands against `tag`, `tag`, `tag`, `caller` and `random`. Each hand starts from full 2,000 stacks, the button moves round each hand, and the blinds go up every 10 hands.

9.2 The tricky turns are: raising isn't allowed, calling would put it all in, a free check as the big blind, heads-up with four seats knocked out, and the top blind level.

9.3 An upload fails on a crash, a reply that isn't an `Action`, or timeouts on more than 1 move in 10. Your page shows each stage as it runs, and the traceback if it fails.

## 10. Testing on your machine

10.1 `allin play` holds each move to 1ms by the clock rather than by computing time, so a few timeouts on a busy laptop are normal. Its `ms/decision` and `max ms` columns show how close you are.

10.2 It doesn't check the 1 second startup allowance or the 256MB memory limit, so check those yourself.
