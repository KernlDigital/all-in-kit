"""House bots to test against. They only use what any bot can: the game state and allin.cards."""

from __future__ import annotations

import random
from collections.abc import Callable

from allin.bot import Action, Bot, GameState
from allin.cards import PAIR, TWO_PAIR, category, chen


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


class TightAggressive(Bot):
    """Raises good starting hands, bets made hands, and gives up on the rest."""

    def act(self, state: GameState) -> Action:
        if state.street == "preflop":
            return self.preflop(state)
        return self.postflop(state)

    def preflop(self, state: GameState) -> Action:
        score = chen(state.hole_cards)
        chips = state.stacks[state.seat] + state.bets[state.seat]
        if chips <= 10 * state.big_blind:  # short: all in or fold
            return raise_to(state, chips) if score >= 7 else check_or_fold(state)
        if score >= 10:
            return raise_to(state, 3 * max(state.bets))
        if score >= 8 and state.to_call <= 3 * state.big_blind:
            return Action.call()
        return check_or_fold(state)

    def postflop(self, state: GameState) -> Action:
        mine = category(state.hole_cards + state.board)
        helps = mine > category(state.board)  # the hole cards improve on the board alone
        if helps and mine >= TWO_PAIR:
            return raise_to(state, max(state.bets) + state.pot * 3 // 4)
        if helps and mine == PAIR and state.to_call <= state.pot // 2:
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
}
