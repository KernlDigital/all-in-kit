"""The JSON line format between the engine and a bot's own process.

Each message is one JSON object on one line. Engine to bot::

    {"type": "start", "seed": 12345}
    {"type": "act", "id": 7, "state": {...}}

Bot to engine::

    {"type": "ready"}
    {"type": "failed", "error": "<text>"}
    {"id": 7, "kind": "raise", "amount": 60}
    {"id": 7, "returned": "<repr>"}
    {"id": 7, "error": "<traceback tail>"}

Everything a bot sends is untrusted, so it is only ever parsed as strict JSON.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from allin.bot import Action, GameState, Move

MAX_REPLY_BYTES = 1024
_MAX_KIND_LENGTH = 20
_UNREADABLE = "an unreadable reply"


class ProtocolError(Exception):
    """A line that isn't a well-formed message."""


@dataclass(frozen=True)
class NotAnAction:
    """A reply the bot made that wasn't an Action, kept as the text of what it was."""

    text: str

    def __repr__(self) -> str:
        return self.text


@dataclass(frozen=True)
class BotRaised:
    """The bot's act method raised; ``traceback`` is the tail of its traceback."""

    traceback: str


def encode(message: dict) -> bytes:
    return json.dumps(message, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def _reject_constant(name: str):
    raise ProtocolError(f"{name} is not valid JSON")


def decode(line: bytes, limit: int = MAX_REPLY_BYTES) -> dict:
    if len(line) > limit:
        raise ProtocolError(f"line is over {limit} bytes")
    try:
        message = json.loads(line.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ProtocolError(f"line is not JSON: {error}") from None
    if not isinstance(message, dict):
        raise ProtocolError("line is not a JSON object")
    return _clean(message)


def _clean(value):
    """A lone surrogate (JSON like "\\ud800") can't be encoded, stored or sent on, so it becomes ?."""
    if isinstance(value, str):
        return value.encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, dict):
        return {_clean(key): _clean(item) for key, item in value.items()}
    return value


def state_to_json(state: GameState) -> dict:
    return {
        "hand_number": state.hand_number,
        "blind_level": state.blind_level,
        "seat": state.seat,
        "hole_cards": list(state.hole_cards),
        "board": list(state.board),
        "street": state.street,
        "button": state.button,
        "small_blind": state.small_blind,
        "big_blind": state.big_blind,
        "pot": state.pot,
        "stacks": list(state.stacks),
        "bets": list(state.bets),
        "in_hand": list(state.in_hand),
        "to_call": state.to_call,
        "min_raise_to": state.min_raise_to,
        "max_raise_to": state.max_raise_to,
        "history": [[m.street, m.seat, m.action.kind, m.action.amount] for m in state.history],
    }


def state_from_json(data: dict) -> GameState:
    history = data["history"]
    return GameState(
        hand_number=data["hand_number"],
        blind_level=data["blind_level"],
        seat=data["seat"],
        hole_cards=tuple(data["hole_cards"]),
        board=tuple(data["board"]),
        street=data["street"],
        button=data["button"],
        small_blind=data["small_blind"],
        big_blind=data["big_blind"],
        pot=data["pot"],
        stacks=tuple(data["stacks"]),
        bets=tuple(data["bets"]),
        in_hand=tuple(data["in_hand"]),
        to_call=data["to_call"],
        min_raise_to=data["min_raise_to"],
        max_raise_to=data["max_raise_to"],
        history=tuple(Move(street, seat, Action(kind, amount)) for street, seat, kind, amount in history),
    )


def parse_decision(message: dict) -> Action | NotAnAction | BotRaised:
    error = message.get("error")
    if isinstance(error, str):
        return BotRaised(error)
    returned = message.get("returned")
    if isinstance(returned, str):
        return NotAnAction(returned)
    kind = message.get("kind")
    amount = message.get("amount")
    if (
        isinstance(kind, str)
        and len(kind) <= _MAX_KIND_LENGTH
        and isinstance(amount, int | float | str)
        and not isinstance(amount, bool)
    ):
        return Action(kind, amount)
    return NotAnAction(_UNREADABLE)
