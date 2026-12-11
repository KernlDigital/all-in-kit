"""House bots to test against. They only use what any bot can: the game state and allin.cards."""

from __future__ import annotations

import random
from collections.abc import Callable

from allin.bot import Action, Bot, GameState
from allin.cards import LOW_VALUE, low_rank


class RandomBot(Bot):
    """Folds a quarter of the time, calls half the time, and otherwise raises a random amount."""

    def __init__(self, seed: int | None = None):
        self.rng = random.Random(seed)

    def act(self, state: GameState) -> Action:
        r = self.rng.random()
        if r < 0.25:
            return check_or_fold(state)
        if r < 0.75 or state.min_raise_to is None or state.max_raise_to is None:
            return Action.call()
        top = min(state.max_raise_to, max(state.min_raise_to, 2 * state.pot))
        return Action.raise_to(self.rng.randint(state.min_raise_to, top))


class CallingStation(Bot):
    """Calls every bet and never raises."""

    def act(self, state: GameState) -> Action:
        return Action.call()


class CheckOrFold(Bot):
    """Checks when it can and folds otherwise, so it plays no part in a hand it isn't given."""

    def act(self, state: GameState) -> Action:
        return check_or_fold(state)


class TightAggressive(Bot):
    """Lowball: raises two low unpaired cards, bets made low hands, and gives up on the rest."""

    def act(self, state: GameState) -> Action:
        if state.street == "preflop":
            return self.preflop(state)
        return self.postflop(state)

    def preflop(self, state: GameState) -> Action:
        low, high = sorted(LOW_VALUE[card[0]] for card in state.hole_cards)
        good = low != high and high <= 8  # two different cards, eight or lower (an ace is low)
        chips = state.stacks[state.seat] + state.bets[state.seat]
        if chips <= 10 * state.big_blind:  # short: all in or fold
            return raise_to(state, chips) if good else check_or_fold(state)
        if good and high <= 5:
            return raise_to(state, 3 * max(state.bets))
        if good and state.to_call <= 3 * state.big_blind:
            return Action.call()
        return check_or_fold(state)

    def postflop(self, state: GameState) -> Action:
        shape, top, *_ = low = low_rank(state.hole_cards + state.board)
        if len(state.board) == 5 and low == low_rank(state.board):  # the board's low is everyone's
            return check_or_fold(state)
        if shape == 0 and top <= 7:  # a seven-low or better
            return raise_to(state, max(state.bets) + state.pot * 3 // 4)
        if shape == 0 and top <= 9 and state.to_call <= state.pot // 2:
            return Action.call()
        return check_or_fold(state)


def raise_to(state: GameState, amount: int) -> Action:
    """Raise to about ``amount``, kept within the legal range; call if raising isn't allowed."""
    if state.min_raise_to is None or state.max_raise_to is None:
        return Action.call()
    return Action.raise_to(min(max(amount, state.min_raise_to), state.max_raise_to))


def check_or_fold(state: GameState) -> Action:
    return Action.check() if state.to_call == 0 else Action.fold()


# Each takes a seed, so local runs can be repeated exactly.
HOUSE_BOTS: dict[str, Callable[[int], Bot]] = {
    "random": RandomBot,
    "caller": lambda seed: CallingStation(),
    "tag": lambda seed: TightAggressive(),
    "out": lambda seed: CheckOrFold(),  # takes the seats of a team removed from the final
}
