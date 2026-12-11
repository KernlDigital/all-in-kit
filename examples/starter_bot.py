"""A starter bot for the twist: legal, but easy to beat. Copy it and make it better.

The twist is lowball: the lowest hand wins. Aces are low, straights and flushes don't count,
and A-2-3-4-5 is the best hand. Any pair is worse than any hand without one. Everything else,
from the deal and the betting to the blinds and the points, is the same as before.

`allin.cards.low_rank(cards)` scores the best five of five to seven cards as a low hand. Compare
two scores with <: the lower one wins. A-2-3-4-5 is (0, 5, 4, 3, 2, 1). The first number is 0
with no pair (1 for a pair, up to 5 for four of a kind), and the rest are the ranks, with an ace
as 1: paired ranks first (three of a kind before a pair), then the others, each highest first.
So 2-2-K-Q-J is (1, 2, 13, 12, 11) and K-K-K-2-2 is (4, 13, 2). `allin.cards.LOW_VALUE` gives
each rank's value ("A" is 1, "K" is 13).

Play it against the house bots with:

    uv run allin play examples/starter_bot.py

What your bot sees on its turn (`state`). Tuples are indexed by seat:

    state.hole_cards     your two cards, e.g. ("As", "Td")
    state.board          the community cards so far
    state.street         "preflop", "flop", "turn" or "river"
    state.seat           your seat
    state.stacks         chips each seat has behind (0 = all in, or knocked out)
    state.bets           chips each seat has put in on this street
    state.in_hand        False once a seat has folded or been knocked out
    state.pot            every chip put in this hand, including this street's bets
    state.to_call        chips you need to call; 0 means you can check
    state.min_raise_to   the smallest raise you can make (None if you can't raise)
    state.max_raise_to   raising to this puts you all in
    state.history        this hand's actions so far
    state.button, state.small_blind, state.big_blind, state.hand_number, state.blind_level

What it can do (return one of these):

    Action.fold()   Action.check()   Action.call()   Action.raise_to(amount)

Raise amounts are totals for the street: if you've bet 20 and raise to 60, you add 40.

Scoring is by finishing place at each table (40, 25, 15, 10, 6 and 4 points), so
staying alive counts as well as winning chips.

How it's run on the night:

- Each decision gets 1ms of the server's computing time. A slower one folds (or checks
  when that's free), and your bot keeps its memory.
- If it crashes, it restarts for its next hand with its memory gone. Three crashes and
  it folds for the rest of that table.
- It can import the standard library, numpy, and allin.bot, allin.cards and allin.house,
  nothing else.
- It gets 1 second of computing time to start, at every table. Build big lookup tables
  beforehand, ship them as files next to your bot, and load them at import.
- At startup a spare copy of your bot plays three made-up turns and is thrown away,
  so first-run costs don't land on a real decision; your constructor runs twice.
"""

from allin.bot import Action, Bot
from allin.cards import LOW_VALUE, low_rank


class StarterBot(Bot):
    def act(self, state):
        if state.street == "preflop":
            low, high = sorted(LOW_VALUE[card[0]] for card in state.hole_cards)
            if low != high and high <= 6 and state.to_call <= 2 * state.big_blind:
                return Action.call()  # two different low cards: see a flop
        else:
            shape, top, *_ = low_rank(state.hole_cards + state.board)
            if shape == 0 and top <= 9 and state.to_call <= state.pot // 3:
                return Action.call()  # no pair, nine or lower: keep going if it's cheap
        return Action.check() if state.to_call == 0 else Action.fold()
