"""Play one hand of no-limit hold'em between bots, using PokerKit for the rules.

PokerKit handles betting, all-ins, side pots and showdowns. This module maps table
seats onto PokerKit's players, deals from a seeded deck, builds the game state each
bot sees, and turns whatever a bot returns into a legal action, recording what
it had to fix.
"""

from __future__ import annotations

import math
import random
import time
import traceback
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field

from pokerkit import Automation, BettingStructure, Card, Deck, Opening, RegularLowHand, State, Street

from allin.bot import CALL, CHECK, FOLD, RAISE, Action, Bot, GameState, Move

STREETS = ("preflop", "flop", "turn", "river")

# Dealing is deliberately not automated: PokerKit would deal from its own shuffle,
# and every card has to come from the seeded deck so hands can be replayed.
AUTOMATIONS = (
    Automation.ANTE_POSTING,
    Automation.BET_COLLECTION,
    Automation.BLIND_OR_STRADDLE_POSTING,
    Automation.HOLE_CARDS_SHOWING_OR_MUCKING,
    Automation.HAND_KILLING,
    Automation.CHIPS_PUSHING,
    Automation.CHIPS_PULLING,
)

# The twist: hold'em's deal and betting, but the lowest hand wins (ace-to-five: aces low,
# straights and flushes don't count, A-2-3-4-5 is best). Records say so, as replays need the same.
HAND_TYPE = RegularLowHand


ERROR = "error"  # the bot raised an exception
INVALID = "invalid"  # the reply made no sense here, so the bot folded or checked
ADJUSTED = "adjusted"  # the reply was changed, keeping what the bot meant
TIMEOUT = "timeout"  # the bot took too long to answer
DIED = "died"  # the bot's process stopped


class BotProblem(Exception):
    """Raised by a bot stand-in to have this exact problem recorded; the bot gives up the move."""

    def __init__(self, kind: str, detail: str):
        super().__init__(kind, detail)
        self.kind = kind
        self.detail = detail


class EngineError(Exception):
    """Raised from a bot's ``act`` for a fault on the engine's side, not the bot's. It isn't
    recorded against the bot: it stops the hand, and with it the table, which can be replayed."""


@dataclass(frozen=True, slots=True)
class Timing:
    """How long one move took, in microseconds. ``cpu_us`` is None when it wasn't measured."""

    wall_us: int
    cpu_us: int | None = None


@dataclass(frozen=True, slots=True)
class Problem:
    """A reply that had to be fixed. ``move`` indexes the hand's moves."""

    move: int
    seat: int
    kind: str  # ERROR, INVALID, ADJUSTED, TIMEOUT or DIED
    detail: str  # what happened; the traceback for errors


@dataclass(frozen=True, slots=True)
class HandRecord:
    """Everything needed to replay a hand, plus how it turned out. Tuples are indexed by seat."""

    seed: int
    hand_number: int
    blind_level: int
    button: int
    blinds: tuple[int, int]
    starting_stacks: tuple[int, ...]
    moves: tuple[Move, ...]
    hole_cards: tuple[tuple[str, ...], ...]
    board: tuple[str, ...]
    final_stacks: tuple[int, ...]
    # Diagnostics, not part of the game: a replay feeds back the fixed actions, so it has none.
    problems: tuple[Problem, ...] = field(default=(), compare=False)
    timings: tuple[Timing, ...] = field(default=(), compare=False)  # one per move


def play_hand(
    bots: Sequence[Bot],
    stacks: Sequence[int],
    button: int,
    blinds: tuple[int, int],
    seed: int,
    hand_number: int = 1,
    blind_level: int = 1,
) -> HandRecord:
    """Play one hand. Seats with no chips sit out; the button must be on a seat with chips."""
    seats = len(bots)
    # PokerKit puts the small blind at player 0 and the button last, so player i
    # sits at table seat order[i]. Heads up, PokerKit makes the button post the small blind.
    order = [(button + 1 + i) % seats for i in range(seats)]
    order = [seat for seat in order if stacks[seat] > 0]
    if order[-1] != button:
        raise ValueError(f"the button is on seat {button}, which has no chips")
    player = {seat: i for i, seat in enumerate(order)}

    def by_seat(values, sitting_out):
        return tuple(values[player[seat]] if seat in player else sitting_out for seat in range(seats))

    state = State(
        AUTOMATIONS, Deck.STANDARD, (HAND_TYPE,), _streets(blinds[1]), BettingStructure.NO_LIMIT,
        True, 0, blinds, 0, [stacks[seat] for seat in order], len(order),
    )
    state.deck_cards = deque(shuffled_deck(seed))

    moves: list[Move] = []
    problems: list[Problem] = []
    timings: list[Timing] = []
    hole_cards = None  # PokerKit drops folded players' cards, so keep them as soon as they're dealt
    while state.status:
        if state.can_deal_hole():
            state.deal_hole()
            if hole_cards is None and not state.can_deal_hole():
                hole_cards = by_seat([_cards(hole) for hole in state.hole_cards], ())
        elif state.can_burn_card():
            state.burn_card()
        elif state.can_deal_board():
            state.deal_board()
        else:
            seat = order[state.actor_index]
            view = GameState(
                hand_number=hand_number,
                blind_level=blind_level,
                seat=seat,
                hole_cards=_cards(state.hole_cards[state.actor_index]),
                board=_cards(state.get_board_cards(0)),
                street=STREETS[state.street_index],
                button=button,
                small_blind=blinds[0],
                big_blind=blinds[1],
                pot=state.total_pot_amount,
                stacks=by_seat(state.stacks, 0),
                bets=by_seat(state.bets, 0),
                in_hand=by_seat(state.statuses, False),
                to_call=state.checking_or_calling_amount,
                **_raise_range(state),
                history=tuple(moves),
            )
            bot = bots[seat]
            started = time.perf_counter()
            try:
                reply = bot.act(view)
            except BotProblem as problem:
                action, _ = legalise(None, view)
                note = (problem.kind, problem.detail)
            except EngineError:
                raise
            except Exception:
                action, _ = legalise(None, view)
                note = (ERROR, traceback.format_exc())
            else:
                action, note = legalise(reply, view)
            wall_us = round((time.perf_counter() - started) * 1_000_000)
            measured = getattr(bot, "last_timing", None)
            timings.append(measured if isinstance(measured, Timing) else Timing(wall_us))
            if note:
                problems.append(Problem(len(moves), seat, *note))
            _apply(state, action)
            moves.append(Move(view.street, seat, action))

    return HandRecord(
        seed=seed,
        hand_number=hand_number,
        blind_level=blind_level,
        button=button,
        blinds=tuple(blinds),
        starting_stacks=tuple(stacks),
        moves=tuple(moves),
        hole_cards=hole_cards,
        board=_cards(state.get_board_cards(0)),
        final_stacks=by_seat(state.stacks, 0),
        problems=tuple(problems),
        timings=tuple(timings),
    )


def _streets(min_bet: int) -> tuple[Street, ...]:
    """No-limit hold'em's streets: two hole cards, then the flop, turn and river."""
    return (
        Street(False, (False, False), 0, False, Opening.POSITION, min_bet, None),
        Street(True, (), 3, False, Opening.POSITION, min_bet, None),
        Street(True, (), 1, False, Opening.POSITION, min_bet, None),
        Street(True, (), 1, False, Opening.POSITION, min_bet, None),
    )


def replay_hand(record: HandRecord) -> HandRecord:
    """Play a recorded hand again from its seed and moves, without the bots."""
    script = _Script(record.moves)
    bots = [script] * len(record.starting_stacks)
    return play_hand(
        bots,
        record.starting_stacks,
        record.button,
        record.blinds,
        record.seed,
        record.hand_number,
        record.blind_level,
    )


def shuffled_deck(seed: int) -> list[Card]:
    deck = list(Deck.STANDARD)
    random.Random(seed).shuffle(deck)
    return deck


def legalise(reply: object, state: GameState) -> tuple[Action, tuple[str, str] | None]:
    """Turn whatever a bot returned into a legal action.

    Returns the action, plus (kind, detail) if the reply had to be fixed:

    - ADJUSTED keeps what the bot meant. Raise sizes are rounded down to whole chips
      and clamped into the legal range, a raise that isn't allowed becomes a call,
      and folding when checking is free becomes a check.
    - INVALID covers everything else, including checking when facing a bet. The bot
      folds, or checks if that's free.

    Calling when checking is free is simply a check, so it isn't a problem.
    """
    free = state.to_call == 0
    passive = Action.check() if free else Action.call()
    give_up = Action.check() if free else Action.fold()
    if not isinstance(reply, Action):
        return give_up, (INVALID, f"returned {reply!r} instead of an Action")
    if reply.kind == CALL:
        return passive, None
    if reply.kind == CHECK:
        return give_up, None if free else (INVALID, f"checked facing a bet of {state.to_call}, so folded")
    if reply.kind == FOLD:
        return give_up, (ADJUSTED, "folded when checking was free, so checked") if free else None
    if reply.kind != RAISE:
        return give_up, (INVALID, f"unknown action {reply.kind!r}")
    amount = reply.amount
    try:
        chips = math.floor(amount)  # refuses text, NaN and infinities, and takes ints of any size
    except (TypeError, ValueError, OverflowError):
        return give_up, (INVALID, f"raise to {amount!r} isn't a number of chips")
    if state.min_raise_to is None or state.max_raise_to is None:
        return passive, (ADJUSTED, f"raised when raising wasn't allowed, so {passive.kind}ed")
    legal = min(max(chips, state.min_raise_to), state.max_raise_to)
    if legal != amount:
        allowed = f"{state.min_raise_to} to {state.max_raise_to}"
        return Action.raise_to(legal), (ADJUSTED, f"raise to {amount} became {legal} (allowed: {allowed})")
    return Action.raise_to(legal), None


class _Script(Bot):
    def __init__(self, moves: Sequence[Move]):
        self.moves = iter(moves)

    def act(self, state: GameState) -> Action:
        move = next(self.moves)
        if move.seat != state.seat:
            raise ValueError(f"record has seat {move.seat} acting, but it's seat {state.seat}'s turn")
        return move.action


def _raise_range(state: State) -> dict[str, int | None]:
    if not state.can_complete_bet_or_raise_to():
        return {"min_raise_to": None, "max_raise_to": None}
    return {
        "min_raise_to": state.min_completion_betting_or_raising_to_amount,
        "max_raise_to": state.max_completion_betting_or_raising_to_amount,
    }


def _apply(state: State, action: Action) -> None:
    if action.kind == FOLD:
        state.fold()
    elif action.kind == RAISE:
        state.complete_bet_or_raise_to(action.amount)
    else:
        state.check_or_call()


def _cards(cards) -> tuple[str, ...]:
    return tuple(f"{card.rank.value}{card.suit.value}" for card in cards)
