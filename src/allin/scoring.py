"""Points for where each bot finishes at a table.

Knocked-out bots place in the order they went out. Two bots knocked out on the
same hand are placed by their stacks at the start of that hand; equal stacks
share the points for the places they cover. If the table hits the hand cap, the
bots still in share the open places by ICM, using their final stacks.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import groupby

from allin.table import TableResult

POINTS = (40, 25, 15, 10, 6, 4)  # 1st to 6th


def icm(stacks: Sequence[int], payouts: Sequence[float]) -> tuple[float, ...]:
    """Each stack's expected payout (Malmuth-Harville): the chance of finishing
    1st is your share of the chips, and so on down for the places that are left."""
    expected = [0.0] * len(stacks)

    def finish(remaining: tuple[int, ...], place: int, chance: float) -> None:
        if place == len(payouts) or not remaining:
            return
        chips = sum(stacks[i] for i in remaining)
        for i in remaining:
            p = chance * stacks[i] / chips
            expected[i] += p * payouts[place]
            finish(tuple(j for j in remaining if j != i), place + 1, p)

    finish(tuple(range(len(stacks))), 0, 1.0)
    return tuple(expected)


def place_points(
    out_on: Sequence[int | None],
    stacks_when_out: Sequence[int | None],
    final_stacks: Sequence[int],
    points: Sequence[float] = POINTS,
) -> tuple[float, ...]:
    """Points by seat. ``out_on`` is the hand each seat was knocked out on (None if it
    lasted), and ``stacks_when_out`` its stack at the start of that hand."""
    seats = len(final_stacks)
    by_place = list(points[:seats]) + [0] * (seats - len(points))
    result = [0.0] * seats

    survivors = [seat for seat in range(seats) if out_on[seat] is None]
    shares = icm([final_stacks[seat] for seat in survivors], by_place[: len(survivors)])
    for seat, share in zip(survivors, shares, strict=True):
        result[seat] = share

    def finish(seat: int) -> tuple[int, int]:
        return out_on[seat], stacks_when_out[seat]

    knocked_out = [seat for seat in range(seats) if out_on[seat] is not None]
    knocked_out.sort(key=finish, reverse=True)
    place = len(survivors)
    for _, tied in groupby(knocked_out, key=finish):
        tied = list(tied)
        share = sum(by_place[place : place + len(tied)]) / len(tied)
        for seat in tied:
            result[seat] = share
        place += len(tied)
    return tuple(result)


def table_points(result: TableResult, points: Sequence[float] = POINTS) -> tuple[float, ...]:
    stacks_when_out = tuple(
        None if hand is None else result.hands[hand - 1].starting_stacks[seat]
        for seat, hand in enumerate(result.out_on)
    )
    return place_points(result.out_on, stacks_when_out, result.final_stacks, points)
