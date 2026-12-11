"""Runs one bot in its own process: ``python -I -B -m allin.harness BOT_FILE``.

The engine sends JSON lines on stdin and reads replies from stdout (see
``allin.protocol``). The bot's own prints go to stderr. This module must not import
PokerKit, because the sandbox the bot runs in doesn't have it.
"""

from __future__ import annotations

import gc
import math
import numbers
import os
import random
import sys
import traceback
from typing import BinaryIO

from allin.bot import Action, Bot, GameState, Move
from allin.loading import BotLoadError, load_bot_class
from allin.protocol import MAX_REPLY_BYTES, ProtocolError, decode, encode, state_from_json

# Requests come from the engine, which is trusted, so they can be longer than replies.
_MAX_REQUEST_BYTES = 1 << 20


def _tail(text: str, message: dict, label: str = "") -> str:
    """Keep the end of ``text`` so that ``message`` with it encodes to at most MAX_REPLY_BYTES.
    When something is cut, ``label`` (the exception's name) goes in front so it still shows."""
    if len(encode({**message, "error": text})) <= MAX_REPLY_BYTES:
        return text
    lead = f"{label} ... " if label else "... "
    room = MAX_REPLY_BYTES - len(encode({**message, "error": lead}))
    text = text[-room:]
    # Escaped characters take up to 6 bytes each, so shrink until it fits.
    while len(encode({**message, "error": lead + text})) > MAX_REPLY_BYTES:
        text = text[max(1, len(text) // 20) :]
    return lead + text


def _error(message: dict, text: str, label: str = "") -> dict:
    return {**message, "error": _tail(text, message, label)}


def _describe(value: object, limit: int) -> str:
    try:
        return repr(value)[:limit]
    except Exception:
        return f"<{type(value).__name__}>"


def _returned(request_id: object, value: object) -> dict:
    """A reply describing a non-action, cut so the encoded line fits the cap."""
    text = _describe(value, 200)
    while len(encode({"id": request_id, "returned": text})) > MAX_REPLY_BYTES:
        text = text[: len(text) * 9 // 10]
    return {"id": request_id, "returned": text}


def _decision(request_id: object, result: object) -> dict:
    if not isinstance(result, Action):
        return _returned(request_id, result)
    kind, amount = result.kind, result.amount
    if not isinstance(kind, str):
        return _returned(request_id, result)
    try:  # numpy's numbers aren't ints or floats, and JSON can't carry them
        if isinstance(amount, bool):
            pass
        elif isinstance(amount, numbers.Integral):
            amount = int(amount)
        elif isinstance(amount, numbers.Real):
            amount = float(amount)
    except Exception:
        pass
    finite = (
        isinstance(amount, int | float)
        and not isinstance(amount, bool)
        and (isinstance(amount, int) or math.isfinite(amount))
    )
    if not finite:
        amount = _describe(amount, 50)
    reply = {"id": request_id, "kind": kind, "amount": amount}
    if len(encode(reply)) > MAX_REPLY_BYTES:
        return _returned(request_id, result)
    return reply


def warm_up_states() -> tuple[GameState, ...]:
    """Three made-up turns from one hand at a six-seat table (2,000 chips, 10/20 blinds),
    seen by seat 3: preflop facing the big blind, the flop facing a bet, and the river
    when checking is free. A spare copy of the bot plays them before the real one is built."""
    preflop = (
        Move("preflop", 3, Action.raise_to(60)),
        *(Move("preflop", seat, Action.fold()) for seat in (4, 5, 0, 1)),
        Move("preflop", 2, Action.call()),
    )
    flop = (*preflop, Move("flop", 2, Action.raise_to(80)))
    river = (
        *flop,
        Move("flop", 3, Action.call()),
        Move("turn", 2, Action.check()),
        Move("turn", 3, Action.check()),
        Move("river", 2, Action.check()),
    )
    common = dict(hand_number=1, blind_level=1, seat=3, hole_cards=("As", "Kd"), button=0)
    blinds = dict(small_blind=10, big_blind=20)
    return (
        GameState(
            **common,
            **blinds,
            board=(),
            street="preflop",
            pot=30,
            stacks=(2000, 1990, 1980, 2000, 2000, 2000),
            bets=(0, 10, 20, 0, 0, 0),
            in_hand=(True,) * 6,
            to_call=20,
            min_raise_to=40,
            max_raise_to=2000,
            history=(),
        ),
        GameState(
            **common,
            **blinds,
            board=("Kh", "7c", "2d"),
            street="flop",
            pot=210,
            stacks=(2000, 1990, 1860, 1940, 2000, 2000),
            bets=(0, 0, 80, 0, 0, 0),
            in_hand=(False, False, True, True, False, False),
            to_call=80,
            min_raise_to=160,
            max_raise_to=1940,
            history=flop,
        ),
        GameState(
            **common,
            **blinds,
            board=("Kh", "7c", "2d", "9s", "4h"),
            street="river",
            pot=290,
            stacks=(2000, 1990, 1860, 1860, 2000, 2000),
            bets=(0,) * 6,
            in_hand=(False, False, True, True, False, False),
            to_call=0,
            min_raise_to=20,
            max_raise_to=1860,
            history=river,
        ),
    )


def _warm_up(spare: Bot) -> None:
    """Pay first-run costs (imports, numpy's first calls, the bot's own code) before the
    first real decision. Whatever the spare copy returns or raises is ignored."""
    for state in warm_up_states():
        try:
            spare.act(state)
        except Exception:
            pass


def _serve(channel_in: BinaryIO, channel_out: BinaryIO, bot_file: str) -> int:
    def send(message: dict) -> None:
        channel_out.write(encode(message))
        channel_out.flush()

    bot = None
    for line in channel_in:
        try:
            request = decode(line, _MAX_REQUEST_BYTES)
        except ProtocolError:
            return 1
        kind = request.get("type")
        if kind == "start" and bot is None:
            random.seed(request["seed"])
            try:
                cls = load_bot_class(bot_file)
                _warm_up(cls())
                # Free the spare now, even if it's in a reference cycle, so it doesn't hold memory
                # into play or get torn down in a real decision. Before re-seeding, in case its
                # __del__ draws from random.
                gc.collect()
                random.seed(request["seed"])  # so the real bot's draws don't depend on the warm-up
                bot = cls()
            except BotLoadError as error:
                send({"type": "failed", "error": _tail(str(error), {"type": "failed"})})
                return 1
            except Exception as error:
                text = traceback.format_exc()
                print(text, end="", file=sys.stderr, flush=True)  # in full: the reply below is cut to 1KB
                send(_error({"type": "failed"}, text, type(error).__name__))
                return 1
            send({"type": "ready"})
        elif kind == "act" and bot is not None:
            request_id = request.get("id")
            try:
                result = bot.act(state_from_json(request["state"]))
            except Exception as error:
                text = traceback.format_exc()
                print(text, end="", file=sys.stderr, flush=True)  # in full: the reply below is cut to 1KB
                send(_error({"id": request_id}, text, type(error).__name__))
            else:
                send(_decision(request_id, result))
        else:
            return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m allin.harness BOT_FILE", file=sys.stderr)
        return 2
    sys.stdout.flush()
    # Keep the message channel on private copies of fds 0 and 1, so nothing the bot
    # prints or writes to those descriptors can reach the engine.
    channel_in = os.fdopen(os.dup(0), "rb")
    channel_out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    # Prints show up as they happen, and aren't lost when the engine kills the process. What
    # the pipe's encoding can't hold (cp1252 on Windows, which -I keeps) is escaped, not raised.
    sys.stdout.reconfigure(line_buffering=True, errors="backslashreplace")
    sys.stderr.reconfigure(errors="backslashreplace")
    devnull = os.open(os.devnull, os.O_RDONLY)
    os.dup2(devnull, 0)
    os.close(devnull)
    try:
        return _serve(channel_in, channel_out, args[0])
    finally:
        channel_in.close()
        try:
            channel_out.close()
        except BrokenPipeError:
            pass


if __name__ == "__main__":
    sys.exit(main())
