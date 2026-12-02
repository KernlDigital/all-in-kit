"""The bot interface: what a bot sees on its turn and what it can do.

A bot subclasses ``Bot`` and implements ``act``::

    class MyBot(Bot):
        def act(self, state: GameState) -> Action:
            if state.to_call == 0:
                return Action.check()
            return Action.fold()

Seats are numbered from 0 around the table. Opponents are identified only by seat.
"""

from __future__ import annotations

from dataclasses import dataclass

FOLD = "fold"
CHECK = "check"
CALL = "call"
RAISE = "raise"


@dataclass(frozen=True, slots=True)
class Action:
    """A bot's decision. For a raise, ``amount`` is the total the bot will have bet
    on this street after raising ("raise to"), not the extra chips added."""

    kind: str
    amount: int = 0

    @classmethod
    def fold(cls) -> Action:
        return cls(FOLD)

    @classmethod
    def check(cls) -> Action:
        return cls(CHECK)

    @classmethod
    def call(cls) -> Action:
        return cls(CALL)

    @classmethod
    def raise_to(cls, amount: int) -> Action:
        return cls(RAISE, amount)


@dataclass(frozen=True, slots=True)
class Move:
    """One action taken during a hand."""

    street: str
    seat: int
    action: Action


@dataclass(frozen=True, slots=True)
class GameState:
    """Everything the acting bot can see. Tuples are indexed by seat; a seat that has
    been knocked out shows a stack of 0 and is never in the hand."""

    hand_number: int  # counts from 1 at each table
    blind_level: int  # counts from 1, as in the published blind schedule
    seat: int  # the acting bot's seat
    hole_cards: tuple[str, ...]  # e.g. ("As", "Td")
    board: tuple[str, ...]
    street: str  # "preflop", "flop", "turn" or "river"
    button: int
    small_blind: int
    big_blind: int
    pot: int  # every chip put in this hand, including this street's bets
    stacks: tuple[int, ...]  # chips behind; 0 means all in
    bets: tuple[int, ...]  # chips put in on this street
    in_hand: tuple[bool, ...]  # False once a seat has folded
    to_call: int  # chips needed to call; 0 means checking is free
    min_raise_to: int | None  # None when raising isn't allowed
    max_raise_to: int | None  # raising to this puts the bot all in
    history: tuple[Move, ...]  # this hand's actions so far, blinds not included


class Bot:
    def act(self, state: GameState) -> Action:
        raise NotImplementedError
