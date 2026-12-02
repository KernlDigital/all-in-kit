"""Play a table: hands between the same bots until one has every chip or the hand cap is hit."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass

from allin.bot import Bot
from allin.hand import HandRecord, play_hand


@dataclass(frozen=True, slots=True)
class Structure:
    """Stacks, blinds and the hand cap. The defaults are the event's."""

    starting_stack: int = 2000
    blind_levels: tuple[tuple[int, int], ...] = (
        (10, 20),
        (15, 30),
        (25, 50),
        (50, 100),
        (75, 150),
        (100, 200),
        (150, 300),
        (200, 400),
    )
    hands_per_level: int = 25  # after the last level, blinds stay there
    max_hands: int = 200


EVENT_STRUCTURE = Structure()


@dataclass(frozen=True, slots=True)
class TableResult:
    seed: int
    hands: tuple[HandRecord, ...]
    final_stacks: tuple[int, ...]
    out_on: tuple[int | None, ...]  # hand number each seat was knocked out on; None if it lasted


def play_table(bots: Sequence[Bot], seed: int, structure: Structure = EVENT_STRUCTURE) -> TableResult:
    """Play a table. Pass fresh bots: the runner keeps using the same ones for every hand."""
    rng = random.Random(seed)
    seats = len(bots)
    stacks = [structure.starting_stack] * seats
    out_on: list[int | None] = [None] * seats
    button = rng.randrange(seats)
    hands = []

    for hand_number in range(1, structure.max_hands + 1):
        level = min((hand_number - 1) // structure.hands_per_level, len(structure.blind_levels) - 1)
        record = play_hand(
            bots,
            stacks,
            button,
            structure.blind_levels[level],
            seed=rng.getrandbits(64),
            hand_number=hand_number,
            blind_level=level + 1,
        )
        hands.append(record)
        stacks = list(record.final_stacks)
        for seat in range(seats):
            if record.starting_stacks[seat] > 0 and stacks[seat] == 0:
                out_on[seat] = hand_number
        if sum(stack > 0 for stack in stacks) == 1:
            break
        button = _next_seat_with_chips(button, stacks)

    return TableResult(seed, tuple(hands), tuple(stacks), tuple(out_on))


def _next_seat_with_chips(seat: int, stacks: Sequence[int]) -> int:
    """The button moves one seat to the left each hand, skipping seats that are out."""
    seats = len(stacks)
    for step in range(1, seats + 1):
        candidate = (seat + step) % seats
        if stacks[candidate] > 0:
            return candidate
    raise ValueError("no seat has chips")
