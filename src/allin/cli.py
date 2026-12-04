"""The allin command."""

from __future__ import annotations

import argparse
import sys
import traceback

try:
    from allin import serve_cli
except ImportError:  # the public kit has no server
    serve_cli = None
from allin.local import BotLoadError, history, parse_lineup, play_match, summary
from allin.runner import RunnerError

DEFAULT_OPPONENTS = "tag,tag,caller,caller,random"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="allin", description="Tools for building All In pokerbots.")
    commands = parser.add_subparsers(dest="command", required=True)
    play = commands.add_parser("play", help="play your bot against others and report its points")
    play.add_argument("bot", help="your bot's .py file")
    play.add_argument(
        "--against",
        default=DEFAULT_OPPONENTS,
        metavar="BOTS",
        help="comma-separated opponents: house bots (tag, caller, random) or other .py files "
        "(default: %(default)s)",
    )
    play.add_argument("--tables", type=int, default=100, help="tables to play (default: %(default)s)")
    play.add_argument("--seed", type=int, default=1, help="change for different deals (default: %(default)s)")
    play.add_argument("--show", type=int, metavar="N", help="also print every hand of table N")
    if serve_cli:
        serve_cli.register(commands)
    args = parser.parse_args(argv)
    if serve_cli and args.command != "play":
        return serve_cli.run(args)

    if args.tables < 1:
        parser.error("--tables must be at least 1")
    if args.show is not None and not 1 <= args.show <= args.tables:
        parser.error(f"--show must be between 1 and {args.tables}")
    try:
        lineup = parse_lineup(args.bot, args.against)
    except BotLoadError as error:
        print(f"allin: {error}", file=sys.stderr)
        return 2
    except RunnerError as error:
        return _runner_failed(error)
    except Exception:
        traceback.print_exc()
        print("allin: couldn't load a bot (the error is above)", file=sys.stderr)
        return 2

    progress = _progress if sys.stderr.isatty() else None
    try:
        match = play_match(lineup, args.tables, args.seed, progress=progress)
    except RunnerError as error:
        return _runner_failed(error)
    print(summary(match))
    if args.show:
        print()
        print(history(match, args.show))
    return 0


def _runner_failed(error: RunnerError) -> int:
    print(f"allin: {error} (a problem running bots on this machine, not in the bot)", file=sys.stderr)
    return 2


def _progress(done: int, total: int) -> None:
    end = "\n" if done == total else ""
    print(f"\rplaying table {done} of {total}", end=end, file=sys.stderr, flush=True)
