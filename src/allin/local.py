"""Play your bot against others on your own machine.

Bot files run in their own processes with the same 1ms limit and crash handling as
on the night; house bots run in this process.
"""

from __future__ import annotations

import random
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from allin.bot import RAISE, Bot, Move
from allin.hand import ADJUSTED, DIED, ERROR, INVALID, STREETS, TIMEOUT, HandRecord, Problem
from allin.house import HOUSE_BOTS
from allin.loading import BotLoadError, load_bot_class
from allin.runner import EVENT_LIMITS, Launcher, Limits, LocalLauncher, check_bot, sandboxed
from allin.scoring import POINTS, table_points
from allin.table import EVENT_STRUCTURE, Structure, TableResult, play_table


def load_bot(path: str | Path) -> Callable[[int], Bot]:
    """Import a bot file and return a function that makes a fresh bot from it."""
    cls = load_bot_class(path)
    return lambda seed: cls()


@dataclass(frozen=True, slots=True)
class Entrant:
    name: str
    make: Callable[[int], Bot] | None  # house bots: takes a seed, returns a fresh bot
    house: bool
    path: Path | None = None  # bot files: run in their own process


def parse_lineup(bot: str | Path, against: str) -> list[Entrant]:
    """Your bot, then each comma-separated opponent: a house bot's name or a bot file."""
    lineup = [_file_entrant(bot)]
    for spec in (s.strip() for s in against.split(",")):
        if spec in HOUSE_BOTS:
            lineup.append(Entrant(spec, HOUSE_BOTS[spec], house=True))
        elif spec.endswith(".py"):
            lineup.append(_file_entrant(spec))
        else:
            houses = ", ".join(HOUSE_BOTS)
            raise BotLoadError(f"unknown opponent {spec!r}: use a house bot ({houses}) or a .py file")
    # Same-named bots from different places (say two files called bot.py) get told apart.
    seen: dict[str, Entrant] = {}
    for i, entrant in enumerate(lineup):
        same = seen.setdefault(entrant.name, entrant)
        if same is not entrant and not (same.house and entrant.house):
            lineup[i] = Entrant(f"{entrant.name}#{i}", entrant.make, entrant.house, entrant.path)
    return lineup


def _file_entrant(path: str | Path) -> Entrant:
    check_bot(Path(path))
    return Entrant(Path(path).stem, None, house=False, path=Path(path))


@dataclass(frozen=True, slots=True)
class PlayedTable:
    entrants: tuple[int, ...]  # index into the lineup of the bot in each seat
    result: TableResult
    points: tuple[float, ...]  # by seat


@dataclass(frozen=True, slots=True)
class Row:
    """One line of the summary. Bots with the same name are merged."""

    name: str
    bots: int  # how many of this bot sat at each table
    points: float  # average points per table
    margin: float  # 95% confidence margin on the average
    wins: int  # tables won outright
    errors: int
    invalid: int
    adjusted: int
    timeouts: int
    deaths: int
    ms_mean: float  # milliseconds per decision on this machine
    ms_max: float


@dataclass(frozen=True, slots=True)
class Match:
    lineup: list[Entrant]
    tables: list[PlayedTable]

    def rows(self) -> list[Row]:
        groups: dict[str, list[int]] = {}
        for i, entrant in enumerate(self.lineup):
            groups.setdefault(entrant.name, []).append(i)
        return sorted((self._row(name, group) for name, group in groups.items()), key=lambda r: -r.points)

    def _row(self, name: str, group: list[int]) -> Row:
        points, wins, kinds = [], 0, dict.fromkeys((ERROR, INVALID, ADJUSTED, TIMEOUT, DIED), 0)
        seconds: list[float] = []
        for table in self.tables:
            seats = [seat for seat, entrant in enumerate(table.entrants) if entrant in group]
            points += [table.points[seat] for seat in seats]
            winner = _winner(table.result)
            wins += winner in seats
            for _, problem in _problems(table, seats):
                kinds[problem.kind] += 1
            for hand in table.result.hands:
                seconds += [
                    timing.wall_us / 1e6
                    for move, timing in zip(hand.moves, hand.timings, strict=False)
                    if move.seat in seats
                ]
        seconds = seconds or [0.0]
        margin = 1.96 * statistics.stdev(points) / len(points) ** 0.5 if len(points) > 1 else 0.0
        return Row(
            name=name,
            bots=len(group),
            points=statistics.fmean(points),
            margin=margin,
            wins=wins,
            errors=kinds[ERROR],
            invalid=kinds[INVALID],
            adjusted=kinds[ADJUSTED],
            timeouts=kinds[TIMEOUT],
            deaths=kinds[DIED],
            ms_mean=1000 * statistics.fmean(seconds),
            ms_max=1000 * max(seconds),
        )


def play_match(
    lineup: Sequence[Entrant],
    tables: int,
    seed: int,
    structure: Structure = EVENT_STRUCTURE,
    progress: Callable[[int, int], None] | None = None,
    launcher: Launcher | None = None,
    limits: Limits = EVENT_LIMITS,
) -> Match:
    """Play ``tables`` tables with the whole lineup, reseating at random for each one."""
    rng = random.Random(seed)
    launcher = launcher or LocalLauncher()
    played = []
    for done in range(1, tables + 1):
        table_seed = rng.getrandbits(64)
        entrants = list(range(len(lineup)))
        rng.shuffle(entrants)
        random.seed(table_seed)  # so bots that use the random module repeat exactly too
        seeds = [rng.getrandbits(32) for _ in entrants]
        files = [seat for seat, e in enumerate(entrants) if lineup[e].path is not None]
        # Each table gets its own processes: a bot's deaths are counted per table.
        paths = [lineup[entrants[s]].path for s in files]
        with sandboxed(paths, [seeds[s] for s in files], launcher, limits) as boxed:
            by_seat = dict(zip(files, boxed, strict=True))
            bots = [by_seat.get(s) or lineup[e].make(seeds[s]) for s, e in enumerate(entrants)]
            result = play_table(bots, table_seed, structure)
        played.append(PlayedTable(tuple(entrants), result, table_points(result)))
        if progress:
            progress(done, tables)
    return Match(list(lineup), played)


def summary(match: Match) -> str:
    seats = len(match.lineup)
    average = sum(POINTS[:seats]) / seats
    lines = [
        f"{len(match.tables)} tables of {seats}. Points for 1st to last: "
        f"{', '.join(str(p) for p in POINTS[:seats])}, so {average:.1f} is average.",
        "",
        f"{'bot':<16}{'points':>8}{'±95%':>7}{'wins':>6}{'errors':>8}{'invalid':>9}{'adjusted':>10}"
        f"{'timeouts':>10}{'deaths':>8}{'ms/decision':>13}{'max ms':>8}",
    ]
    for row in match.rows():
        lines.append(
            f"{row.name:<16}{row.points:>8.1f}{row.margin:>7.1f}{row.wins:>6}{row.errors:>8}"
            f"{row.invalid:>9}{row.adjusted:>10}{row.timeouts:>10}{row.deaths:>8}"
            f"{row.ms_mean:>13.3f}{row.ms_max:>8.1f}"
        )
    capped = sum(_winner(table.result) is None for table in match.tables)
    lines += ["", f"{capped} of {len(match.tables)} tables reached the hand cap and were split by ICM."]

    for i, entrant in enumerate(match.lineup):
        if not entrant.house:
            lines += _first_problems(match, i)
    lines += [
        "",
        "Decisions were held to 1ms on this machine. "
        "On the night the limit is 1ms of the server's computing time, and the server may be slower.",
    ]
    return "\n".join(lines)


def history(match: Match, number: int) -> str:
    """Every hand of table ``number`` (counting from 1), with all hole cards shown."""
    table = match.tables[number - 1]
    labels = [f"{seat}:{match.lineup[e].name}" for seat, e in enumerate(table.entrants)]
    return f"Table {number}, " + table_history(labels, table.result, table.points)


def table_history(labels: Sequence[str], result: TableResult, points: Sequence[float]) -> str:
    """The table's seed and seats, every hand with all hole cards shown, and the points."""
    lines = [f"seed {result.seed}. Seats: {', '.join(labels)}"]
    for hand in result.hands:
        lines += _hand_lines(hand, labels)
    scored = ", ".join(f"{labels[seat]} {p:g}" for seat, p in enumerate(points))
    lines += ["", f"Points: {scored}"]
    return "\n".join(lines)


def _winner(result: TableResult) -> int | None:
    """The seat that won every chip, or None if the table hit the hand cap."""
    left = [seat for seat, out in enumerate(result.out_on) if out is None]
    return left[0] if len(left) == 1 else None


def _problems(table: PlayedTable, seats: Sequence[int]):
    for hand in table.result.hands:
        for problem in hand.problems:
            if problem.seat in seats:
                yield hand, problem


def _first_problems(match: Match, entrant: int) -> list[str]:
    lines = []
    for kind in (ERROR, INVALID, ADJUSTED, TIMEOUT, DIED):
        found = [
            (number, hand, problem)
            for number, table in enumerate(match.tables, 1)
            for hand, problem in _problems(table, [s for s, e in enumerate(table.entrants) if e == entrant])
            if problem.kind == kind
        ]
        if found:
            number, hand, problem = found[0]
            name = match.lineup[entrant].name
            where = f"table {number}, hand {hand.hand_number}"
            detail = _printable(problem.detail.rstrip())
            lines += ["", f"{name}: {len(found)} {kind}. The first, at {where}:", detail]
    return lines


def _hand_lines(hand: HandRecord, labels: Sequence[str]) -> list[str]:
    small, big = hand.blinds
    seats = len(labels)
    dealt = [seat for seat in range(seats) if hand.starting_stacks[seat] > 0]
    after_button = [s for s in ((hand.button + k) % seats for k in range(1, seats + 1)) if s in dealt]
    # Heads up, the button posts the small blind.
    blinds = after_button[-1:] + after_button[:1] if len(dealt) == 2 else after_button[:2]
    seated = [f"{labels[s]} {hand.starting_stacks[s]} {' '.join(hand.hole_cards[s])}" for s in dealt]
    lines = [
        "",
        f"Hand {hand.hand_number}, level {hand.blind_level}. Button {labels[hand.button]}, "
        f"blinds {labels[blinds[0]]} {small} and {labels[blinds[1]]} {big}",
        "  " + "   ".join(seated),
    ]
    problems = {problem.move: problem for problem in hand.problems}
    board = {"preflop": (), "flop": hand.board[:3], "turn": hand.board[3:4], "river": hand.board[4:5]}
    for street in STREETS:
        moves = [(i, move) for i, move in enumerate(hand.moves) if move.street == street]
        if not moves and not board[street]:
            continue
        cards = " ".join(board[street])
        opened = street == "preflop"  # the blinds open the betting preflop
        said = []
        for i, move in moves:
            said.append(_describe(move, labels, problems.get(i), opened))
            opened = opened or move.action.kind == RAISE
        said = ", ".join(said) or "no betting"
        lines.append(f"  {street}{' ' + cards if cards else ''}: {said}")
    changes = [
        f"{labels[s]} {hand.final_stacks[s] - hand.starting_stacks[s]:+d}"
        for s in dealt
        if hand.final_stacks[s] != hand.starting_stacks[s]
    ]
    lines.append(f"  result: {', '.join(changes)}")
    out = [labels[s] for s in dealt if hand.final_stacks[s] == 0]
    if out:
        lines.append(f"  knocked out: {', '.join(out)}")
    return lines


def _describe(move: Move, labels: Sequence[str], problem: Problem | None, opened: bool) -> str:
    action = move.action
    raises = f"raises to {action.amount}" if opened else f"bets {action.amount}"
    verb = {"fold": "folds", "check": "checks", "call": "calls"}.get(action.kind, raises)
    text = f"{labels[move.seat]} {verb}"
    if problem:
        last_line = problem.detail.strip().splitlines()[-1:] or [""]
        text += f" [{problem.kind}: {_printable(last_line[0])}]"
    return text


def _printable(text: str) -> str:
    """A bot's own words with control characters shown as ?, so they can't drive the terminal."""
    return "".join(c if c.isprintable() or c in "\n\t" else "?" for c in text)
