"""Card helpers. Cards are two-character strings: rank then suit, e.g. "As", "Td", "2c"."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from itertools import combinations

RANKS = "23456789TJQKA"

HIGH_CARD, PAIR, TWO_PAIR, TRIPS, STRAIGHT, FLUSH, FULL_HOUSE, QUADS, STRAIGHT_FLUSH = range(9)


def rank(card: str) -> int:
    """2 for a two, up to 14 for an ace."""
    return RANKS.index(card[0]) + 2


def category(cards: Sequence[str]) -> int:
    """The best hand category among the cards, from HIGH_CARD (0) to STRAIGHT_FLUSH (8).
    Works with any number of cards; fewer than five can still make pairs and trips."""
    ranks = [rank(card) for card in cards]
    counts = sorted(Counter(ranks).values(), reverse=True) + [0, 0]
    by_suit = [[rank(card) for card in cards if card[1] == suit] for suit in "cdhs"]
    flush = max(by_suit, key=len)
    if len(flush) >= 5 and _has_straight(flush):
        return STRAIGHT_FLUSH
    if counts[0] == 4:
        return QUADS
    if counts[0] == 3 and counts[1] >= 2:
        return FULL_HOUSE
    if len(flush) >= 5:
        return FLUSH
    if _has_straight(ranks):
        return STRAIGHT
    if counts[0] == 3:
        return TRIPS
    if counts[0] == 2 and counts[1] == 2:
        return TWO_PAIR
    if counts[0] == 2:
        return PAIR
    return HIGH_CARD


def chen(hole: Sequence[str]) -> int:
    """Bill Chen's quick score for two hole cards: 20 for a pair of aces, down to
    about -1 for the worst hands. Around 10 or more is a strong starting hand."""
    high, low = sorted((rank(card) for card in hole), reverse=True)
    score = {14: 10, 13: 8, 12: 7, 11: 6}.get(high, high / 2)
    if high == low:
        return math.ceil(max(score * 2, 5))
    if hole[0][1] == hole[1][1]:
        score += 2
    gap = high - low - 1
    score -= (0, 1, 2, 4)[gap] if gap < 4 else 5
    if gap <= 1 and high < 12:
        score += 1
    return math.ceil(score)


def _has_straight(ranks: Sequence[int]) -> bool:
    present = set(ranks)
    if 14 in present:
        present.add(1)  # an ace also plays low
    return any(all(top - k in present for k in range(5)) for top in present)


# ---- Lowball: the lowest hand wins -------------------------------------------------

# Aces are low, so an ace is 1 here; straights and flushes don't count.
LOW_VALUE = {r: i + 2 for i, r in enumerate("23456789TJQK")} | {"A": 1}
_SHAPES = {(1, 1, 1, 1, 1): 0, (2, 1, 1, 1): 1, (2, 2, 1): 2, (3, 1, 1): 3, (3, 2): 4, (4, 1): 5}


def low_rank(cards: Sequence[str]) -> tuple[int, ...]:
    """How good the best five of these cards are as a low hand: compare two with <, and lower wins.

    A-2-3-4-5 is the best, (0, 5, 4, 3, 2, 1). The first number is 0 with no pair, then 1 for a
    pair, 2 two pair, 3 three of a kind, 4 a full house, 5 four of a kind. The rest are the ranks
    that decide ties, with an ace as 1: paired ranks first (three of a kind before a pair), then
    the others, each highest first. So 2-2-K-Q-J is (1, 2, 13, 12, 11) and K-K-K-2-2 is (4, 13, 2).
    """
    values = [LOW_VALUE[card[0]] for card in cards]
    if len(values) < 5:
        raise ValueError("low_rank needs at least five cards")
    distinct = sorted(set(values))
    if len(distinct) >= 5:  # the five lowest different ranks make the best hand
        return (0, *reversed(distinct[:5]))
    return min(_low_key(five) for five in combinations(values, 5))


def _low_key(five: Sequence[int]) -> tuple[int, ...]:
    groups = sorted(Counter(five).items(), key=lambda kv: (-kv[1], -kv[0]))
    return (_SHAPES[tuple(n for _, n in groups)], *(value for value, _ in groups))
