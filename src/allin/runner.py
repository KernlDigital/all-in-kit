"""Run each bot file in its own process, and hold it to the time limit from outside.

``SandboxedBot`` is a stand-in that ``play_hand`` calls like any other bot. It owns one
bot process, running ``allin.harness``, and exchanges numbered JSON lines with it (see
``allin.protocol``). A ``Launcher`` makes the process. ``LocalLauncher`` runs a plain
subprocess, timed by the wall clock and never paused. Only how a process is timed and
paused depends on its launcher: the decision rules here are the same for every one.

The table never waits past a bot's budget. A bot that goes over is paused, its move is
given up, and its late reply is discarded at its next turn, after it has finished the
late work. That work counts toward the new decision.

A bot whose process exits, gets stuck or fails to start has died. It gives up the rest of
that hand, and a fresh process starts at its first decision in a later hand. After
``Limits.deaths`` deaths it's retired, and gives up every decision left at the table.

A fault on the engine's side, such as a process that can't be launched, isn't a death: it
raises RunnerError out of the table, which can then be played again.
"""

from __future__ import annotations

import logging
import os
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from io import BufferedIOBase
from pathlib import Path
from typing import Literal, NoReturn, Protocol

from allin.bot import Action, Bot, GameState
from allin.hand import DIED, ERROR, TIMEOUT, BotProblem, EngineError, Timing
from allin.loading import BotLoadError
from allin.protocol import (
    MAX_REPLY_BYTES,
    BotRaised,
    NotAnAction,
    ProtocolError,
    decode,
    encode,
    parse_decision,
    state_to_json,
)


@dataclass(frozen=True, slots=True)
class Limits:
    """What a bot may use. Times are in microseconds."""

    decision_us: int = 1_000  # per decision: CPU time on the server, wall time locally
    backstop_us: int = 20_000  # wall time per decision, however little CPU it used
    stuck_us: int = 10_000  # spent on one unanswered request before the bot counts as stuck
    stuck_wall_us: int = 250_000  # the same, for a process timed by the wall clock (locally)
    stuck_behind: int = 10  # or this many requests unanswered, or pauses in a row longer than the backstop
    startup_us: int = 1_000_000  # CPU time to import and construct the bot (not applied locally)
    startup_wall_us: int = 5_000_000
    deaths: int = 3  # at one table, before the bot is retired
    reply_bytes: int = MAX_REPLY_BYTES  # the longest reply line, newline included
    output_bytes: int = 65_536  # of prints and stderr kept per process


EVENT_LIMITS = Limits()

_log = logging.getLogger(__name__)

_UNREADABLE = "an unreadable reply"
_UNPAUSABLE = "couldn't be paused or resumed"
_SLOW_START = "took longer than the startup allowance (loading the bot and three warm-up turns)"
_MIN_WAIT_US = 1_000  # each wait for a bot to start is at least this, so a blocked one isn't polled nonstop
_CHUNK = 65_536
_EXIT_GRACE_S = 0.1  # how long a process that closed its channel gets to finish exiting
# A blocking wait can run on to the next tick of the system timer, which is 15.6ms by default
# on Windows, so there the end of each wait polls instead.
_COARSE_S = 0.016 if sys.platform == "win32" else 0.0
_POLL_S = 0.0001
_END = object()  # queued by the reader thread at end of file
TOO_SLOW = "too slow"  # the start of a death for spending far too long on one move
_REPLIED_LATE = object()  # its reply came in after the backstop


class ChannelClosed(Exception):
    """The bot's message channel closed: its process exited, or it closed its end."""


class RunnerError(EngineError):
    """A bot couldn't be run, through no fault of its own: its process couldn't be launched
    or set up. It stops the table, which can be played again."""


class BotProcess:
    """A bot's harness running as a plain subprocess, which is how bots run locally.

    Usage is the wall clock and the process is never paused; a process that measures CPU
    time or pauses the bot between turns extends this. Reader threads drain the bot's
    replies and captured output as they arrive, so the bot never blocks on a full pipe.
    """

    measures_cpu = False

    def __init__(self, popen: subprocess.Popen, limits: Limits):
        self._popen = popen
        self._messages: queue.SimpleQueue = queue.SimpleQueue()
        self._closed = False
        self._stopped_reading = False
        # A bot that stops reading its requests mustn't block the engine on a full pipe.
        # shortcut: Windows pipes can't be non-blocking before Python 3.12, and there only a
        # bot's own local run could hang; drop the check once the kit needs 3.12.
        if sys.platform != "win32":
            os.set_blocking(popen.stdin.fileno(), False)
        self._kept = bytearray()
        self._cut = False
        self._output_bytes = limits.output_bytes
        readers = [(self._read_messages, popen.stdout, limits.reply_bytes, limits.stuck_behind)]
        if popen.stderr is not None:
            readers.append((self._keep_output, popen.stderr, limits.output_bytes))
        self._threads = [threading.Thread(target=read, args=args, daemon=True) for read, *args in readers]
        for thread in self._threads:
            thread.start()

    def send(self, message: dict) -> None:
        data = encode(message)
        try:
            written = os.write(self._popen.stdin.fileno(), data)
        except BlockingIOError:
            written = 0
        except (OSError, ValueError) as error:  # a broken pipe, or already closed
            raise ChannelClosed from error
        if written < len(data):  # the pipe is full: the bot has stopped reading its requests
            self._stopped_reading = True
            raise ChannelClosed

    def receive(self, timeout_us: int) -> dict | ProtocolError | None:
        """The next reply, or None if none arrives within ``timeout_us``."""
        if self._closed:
            raise ChannelClosed
        try:
            message = self._next(timeout_us / 1_000_000)
        except queue.Empty:
            return None
        if message is _END:
            self._closed = True
            raise ChannelClosed
        return message

    def _next(self, timeout_s: float) -> object:
        """The next queued item, waiting at most ``timeout_s``. Raises queue.Empty. Only the
        part of the wait that a coarse timer can't overrun blocks; the rest polls."""
        deadline = time.perf_counter() + timeout_s
        if timeout_s > _COARSE_S:
            try:
                return self._messages.get(timeout=timeout_s - _COARSE_S)
            except queue.Empty:
                pass
        while True:
            try:
                return self._messages.get_nowait()
            except queue.Empty:
                if time.perf_counter() >= deadline:
                    raise
            time.sleep(_POLL_S)

    def usage_us(self) -> int:
        return time.perf_counter_ns() // 1000

    def pause(self) -> None:
        """Stop the bot running until it's resumed. Raises TimeoutError if that takes too long."""

    def resume(self) -> None:
        """Let the bot run again. Raises TimeoutError if that takes too long."""

    def setup_failure(self) -> str | None:
        """Why the process failed before the bot ran, if that was the engine's side failing,
        not the bot. Asked after ``exit_reason`` when the channel closes during startup. A
        plain subprocess has nothing to set up that could fail after it's launched."""
        return None

    def exit_reason(self) -> str:
        if self._stopped_reading:
            return "stopped reading its requests"
        try:
            code = self._popen.wait(_EXIT_GRACE_S)
        except subprocess.TimeoutExpired:
            return "closed its message channel"
        return f"killed by signal {-code}" if code < 0 else f"exited with code {code}"

    def kill(self) -> None:
        """Kill and reap the process. Safe to call more than once."""
        if self._popen.poll() is None:
            self._popen.kill()
        self._popen.wait()
        try:
            self._popen.stdin.close()
        except OSError:  # it couldn't flush, but the pipe is closed anyway
            pass
        for thread in self._threads:
            thread.join(timeout=1)  # a child the bot started could hold the pipes open

    def output(self) -> str:
        """The captured prints and stderr; empty when output goes to the terminal."""
        text = bytes(self._kept).decode("utf-8", errors="replace").replace("\0", "?")  # NULs upset stores
        if self._cut:
            text += f"\n[output cut at {self._output_bytes // 1024}KB]"
        return text

    def _read_messages(self, pipe: BufferedIOBase, limit: int, most_unread: int) -> None:
        """Split the bot's replies into lines and parse them.

        An over-long line becomes one ProtocolError, and the rest of it is skipped up to the
        next newline. Real replies never pile up past one per outstanding request, which is
        at most ``most_unread``. Past that the bot is flooding the channel: one ProtocolError
        is queued, and its lines are dropped unparsed until the queue has been read.
        """

        def put(item: dict | ProtocolError) -> bool:
            if self._messages.qsize() < most_unread:
                self._messages.put(item)
                return True
            self._messages.put(ProtocolError(f"more than {most_unread} lines unread"))
            return False

        partial = b""
        skipping = False  # inside a line that's being dropped
        flooding = False
        try:
            while chunk := pipe.read1(_CHUNK):
                if flooding and not self._messages.empty():
                    skipping = not chunk.endswith(b"\n")
                    continue
                flooding = False
                data, partial, start = partial + chunk, b"", 0
                while not flooding and (end := data.find(b"\n", start)) != -1:
                    line, start = data[start : end + 1], end + 1
                    if skipping:
                        skipping = False
                    elif not put(_parse(line, limit)):
                        flooding, skipping = True, not data.endswith(b"\n")
                if flooding or skipping:
                    continue  # the rest of this data is dropped
                partial = data[start:]
                if len(partial) >= limit:  # with its newline, it will be over the limit
                    partial, skipping = b"", True
                    flooding = not put(ProtocolError(f"line is over {limit} bytes"))
        except (OSError, ValueError):
            pass
        finally:
            pipe.close()
            self._messages.put(_END)

    def _keep_output(self, pipe: BufferedIOBase, limit: int) -> None:
        try:
            while chunk := pipe.read1(_CHUNK):
                room = limit - len(self._kept)  # never negative: no more than the limit is kept
                self._kept += chunk[:room]
                self._cut = self._cut or len(chunk) > room
        except (OSError, ValueError):
            pass
        finally:
            pipe.close()


def _parse(line: bytes, limit: int) -> dict | ProtocolError:
    try:
        return decode(line, limit)
    except ProtocolError as error:
        return error


class Launcher(Protocol):
    def launch(self, bot: Path, limits: Limits) -> BotProcess: ...


class LocalLauncher:
    """Runs bots as plain subprocesses. Their output goes to the terminal, or is captured."""

    def __init__(self, output: Literal["inherit", "capture"] = "inherit"):
        if output not in ("inherit", "capture"):
            raise ValueError(f"output must be 'inherit' or 'capture', not {output!r}")
        self.output = output

    def launch(self, bot: Path, limits: Limits) -> BotProcess:
        popen = subprocess.Popen(
            [sys.executable, "-I", "-B", "-m", "allin.harness", str(bot)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if self.output == "capture" else None,
        )
        return BotProcess(popen, limits)


class SandboxedBot(Bot):
    """Plays a bot file in its own process, with the time limit enforced from outside."""

    def __init__(self, bot: Path, seed: int, launcher: Launcher, limits: Limits = EVENT_LIMITS):
        self.bot = Path(bot)
        self.seed = seed
        self.launcher = launcher
        self.limits = limits
        self.deaths = 0
        self.retired = False
        self.died_in_hand: int | None = None
        self.last_timing = Timing(0)
        self.startup_usage_us = 0  # the current process's usage when it became ready
        self.clock_us = 0  # wall time spent starting its processes and waiting for their replies
        self._process: BotProcess | None = None  # None until it starts, and after it dies or fails to
        self._start_failure: str | None = None  # why the last start failed, until that's reported
        self._dead_output: list[str] = []  # from the processes that have died
        self._unkilled: list[BotProcess] = []  # dead processes that killing failed on, tried again by close
        self._last_id = 0  # requests to each process are numbered from 1
        self._pending: dict[int, int] = {}  # unanswered request -> usage when it was sent
        self._slow_pauses = 0  # the current process's latest pauses in a row that outlasted the backstop

    def start(self) -> None:
        """Launch the bot and wait for it to be ready. If the bot doesn't start, the reason
        is kept for its first decision, where it's a death. Raises RunnerError if that's the
        engine's fault instead."""
        self._start_failure = self._launch(self.seed)

    @property
    def start_failure(self) -> str | None:
        """Why the last start failed, until it's reported as a death at the bot's first decision."""
        return self._start_failure

    def act(self, state: GameState) -> Action | NotAnAction:
        self.last_timing = Timing(0)
        hand = state.hand_number
        if self.retired or self.died_in_hand == hand:
            return Action.check() if state.to_call == 0 else Action.fold()
        if self._process is None and self._start_failure is None:  # never started, or died in an earlier hand
            self._start_failure = self._launch(self.seed + self.deaths)  # not part of this decision
        if self._start_failure is not None:
            self._died(hand, f"didn't start: {self._start_failure}")
        proc = self._process
        assert proc is not None  # a start that didn't fail leaves a process
        try:
            self._drain(proc)
        except ChannelClosed:
            self._died(hand, proc.exit_reason())
        if stuck := self._stuck(proc):
            self._died(hand, stuck)

        start = proc.usage_us()  # read while it's still paused, so all the CPU it uses counts
        try:
            proc.resume()
        except TimeoutError:
            self._died(hand, _UNPAUSABLE)
        began = _now_us()
        try:
            answer = self._exchange(proc, state, start, began)
        except ChannelClosed:
            self.last_timing = Timing(_now_us() - began)
            self._died(hand, proc.exit_reason())
        except TimeoutError:  # from pausing or resuming it
            self.last_timing = Timing(_now_us() - began)
            self._died(hand, _UNPAUSABLE)
        except BaseException:
            proc.pause()  # a fault on the engine's side mustn't leave the bot running between turns
            raise
        used = proc.usage_us() - start  # only trusted now the process is paused
        self.last_timing = Timing(_now_us() - began, used if proc.measures_cpu else None)
        if stuck := self._stuck(proc):
            self._died(hand, stuck)
        self.clock_us += self.last_timing.wall_us

        limits = self.limits
        late = answer is None or answer is _REPLIED_LATE
        if late and used < limits.decision_us:  # only the wall clock ran out
            what = "no reply within" if answer is None else "replied after"
            raise BotProblem(TIMEOUT, f"{what} the {_ms(limits.backstop_us)} backstop (used {used}µs of CPU)")
        if late or used > limits.decision_us:
            raise BotProblem(TIMEOUT, f"over the {_ms(limits.decision_us)} limit (used {used}µs)")
        if isinstance(answer, BotRaised):
            raise BotProblem(ERROR, answer.traceback)
        return answer

    def close(self) -> None:
        """Kill the bot's process, and any a death failed to kill. Safe to call more than
        once, and never raises, so a table's result is never lost to its cleanup. A process
        that still can't be killed is logged and left, for the server to clear away once no
        table is running."""
        for proc in [*self._unkilled, self._process]:
            if proc is not None:
                try:
                    proc.kill()
                except Exception:
                    _log.error("couldn't kill a process of %s; leaving it", self.bot, exc_info=True)
        self._unkilled = []

    def usage_us(self) -> int | None:
        """The current process's usage (see ``BotProcess.usage_us``), or None if it has none.
        Only exact while the process is paused."""
        return self._process.usage_us() if self._process is not None else None

    def output(self) -> str:
        """What its processes printed, oldest first; empty when output goes to the terminal."""
        current = [self._process.output()] if self._process is not None else []
        return "".join(self._dead_output + current)

    def _launch(self, seed: int) -> str | None:
        """Start a process and wait for it to be ready. Returns why the bot didn't start, if
        it didn't. Raises RunnerError if the process couldn't be launched or set up."""
        self._last_id = 0
        self._pending = {}
        self._slow_pauses = 0
        began = _now_us()
        try:
            proc = self._process = self.launcher.launch(self.bot, self.limits)
        except Exception as error:
            raise RunnerError(f"couldn't launch {self.bot}: {error}") from error
        start = proc.usage_us()
        try:
            proc.send({"type": "start", "seed": seed})
            message = self._wait_until_ready(proc, start, began)
        except ChannelClosed:
            reason = proc.exit_reason()
            failure = proc.setup_failure()
            if failure is not None:
                self._discard_process()
                raise RunnerError(f"couldn't set up the process for {self.bot}: {failure}") from None
        else:
            if message is None:
                reason = _SLOW_START
            elif isinstance(message, dict) and message.get("type") == "ready":
                reason = self._pause_when_ready(proc, start)
                if reason is None:
                    return None
            elif isinstance(message, dict) and message.get("type") == "failed":
                error = message.get("error")
                reason = error if isinstance(error, str) else f"sent {_UNREADABLE}"
            else:
                reason = f"sent {_UNREADABLE}"
        finally:
            self.clock_us += _now_us() - began
        self._discard_process()
        return reason

    def _wait_until_ready(self, proc: BotProcess, start: int, began: int) -> dict | ProtocolError | None:
        """The first message, or None if the startup allowance runs out first. Usage counts
        toward the allowance only when the process measures CPU time; otherwise only the
        wall limit applies. Each wait is at least 1ms, so the last one can overrun the CPU
        allowance a little: ``_pause_when_ready`` checks it again."""
        limits = self.limits
        while True:
            remaining = limits.startup_wall_us - (_now_us() - began)
            if proc.measures_cpu:
                remaining = min(remaining, limits.startup_us - (proc.usage_us() - start))
            if remaining <= 0:
                return None
            message = proc.receive(max(remaining, _MIN_WAIT_US))
            if message is not None:
                return message
            # The wait ended before the allowance did (it was waiting for the CPU): wait again.

    def _pause_when_ready(self, proc: BotProcess, start: int) -> str | None:
        """Pause a process that says it's ready, and check its CPU time is within the
        allowance. Returns why it didn't start after all, if it didn't."""
        try:
            proc.pause()
        except TimeoutError:
            return _UNPAUSABLE
        self.startup_usage_us = proc.usage_us()
        if proc.measures_cpu and self.startup_usage_us - start > self.limits.startup_us:
            return _SLOW_START
        return None

    def _exchange(
        self, proc: BotProcess, state: GameState, start: int, began: int
    ) -> Action | NotAnAction | BotRaised | object | None:
        """Send the request and wait, within the budget, for its reply. Returns the parsed
        reply, None if the budget ran out first, or _REPLIED_LATE if the reply came in after the
        backstop. The process is paused when this returns.

        Pausing the bot doesn't count toward the backstop: the kernel can take tens of
        milliseconds to freeze even an idle bot, while its woken threads wait for a CPU to
        stop on. A bot that holds up its own freeze is caught as stuck instead (_pause)."""
        self._last_id += 1
        request = self._last_id
        proc.send({"type": "act", "id": request, "state": state_to_json(state)})
        self._pending[request] = start
        limits = self.limits
        pausing = 0  # µs spent pausing it, which isn't its time
        while True:
            remaining = min(
                limits.decision_us - (proc.usage_us() - start),
                limits.backstop_us - (_now_us() - began - pausing),
            )
            message = proc.receive(max(remaining, 0))
            if message is None:  # waited out the budget
                pausing += self._pause(proc)
                if (
                    proc.usage_us() - start >= limits.decision_us
                    or _now_us() - began - pausing >= limits.backstop_us
                ):
                    return None
                proc.resume()  # it was waiting for the CPU, not computing: give it the rest
                continue
            replied_to = self._replied_to(message)
            if replied_to is None:
                self._answered(request)
                answer = NotAnAction(_UNREADABLE)
            else:
                self._answered(replied_to)
                if replied_to < request:  # a late reply: discard it
                    if remaining > 0:
                        continue
                    self._pause(proc)  # the budget ran out while late replies kept coming
                    return None
                answer = parse_decision(message)
            replied = _now_us() - began - pausing
            self._pause(proc)
            return answer if replied < limits.backstop_us else _REPLIED_LATE

    def _pause(self, proc: BotProcess) -> int:
        """Pause the bot after its turn, and return how long that took in µs. A bot can hold
        up its own freeze by keeping a thread in uninterruptible I/O, so pauses longer than
        the whole backstop count toward stuck while they come one after another."""
        began = _now_us()
        proc.pause()
        took = _now_us() - began
        # A loaded host freezes an honest bot slowly now and then, so only a run of them counts.
        self._slow_pauses = self._slow_pauses + 1 if took >= self.limits.backstop_us else 0
        return took

    def _drain(self, proc: BotProcess) -> None:
        """Take the late replies that arrived since the last decision. The reader queues at
        most ``stuck_behind + 1`` items and then end of file, so that's all this takes: a bot
        still writing can't keep it going, and anything newer is left for the decision."""
        for _ in range(self.limits.stuck_behind + 2):
            message = proc.receive(0)
            if message is None:
                return
            replied_to = self._replied_to(message)
            if replied_to is not None:
                self._answered(replied_to)

    def _replied_to(self, message: dict | ProtocolError) -> int | None:
        """The request a reply answers, or None if it isn't a readable reply to one that was sent."""
        if isinstance(message, dict):
            request = message.get("id")
            if type(request) is int and 1 <= request <= self._last_id:
                return request
        return None

    def _answered(self, request: int) -> None:
        """Replies come in order, so a reply answers its own request and every earlier one."""
        self._pending = {r: usage for r, usage in self._pending.items() if r > request}

    def _stuck(self, proc: BotProcess) -> str | None:
        """Why the bot is stuck, if it is: it has spent too long on its oldest unanswered request,
        or has too many unanswered, or too many slow pauses in a row. Usage is read while the process is
        paused. The wall clock can't tell a bot that's computing from one waiting for the CPU, or
        from a wait that ran late, so a process timed by it gets the longer ``stuck_wall_us``."""
        limits = self.limits
        if len(self._pending) >= limits.stuck_behind or self._slow_pauses >= limits.stuck_behind:
            return "stuck"
        oldest = next(iter(self._pending.values()), None)  # requests are pending in the order sent
        limit = limits.stuck_us if proc.measures_cpu else limits.stuck_wall_us
        if oldest is not None and proc.usage_us() - oldest >= limit:
            # Teams read this: say it was too slow, not that it crashed.
            allowed = f"{limits.decision_us / 1000:g}ms"
            return f"{TOO_SLOW}: used over {limit // 1000}ms on one move, and the limit is {allowed}"
        return None

    def _died(self, hand_number: int, reason: str) -> NoReturn:
        """Kill the process, count the death, and report it. The bot gives up the rest of
        this hand, and restarts in a later one unless that was its last death."""
        self._discard_process()
        self._start_failure = None
        self.clock_us += self.last_timing.wall_us  # of the decision it died in; 0 if it died before one
        self.deaths += 1
        self.died_in_hand = hand_number
        if self.deaths >= self.limits.deaths:
            self.retired = True
            reason += "; out for the rest of this table"
        raise BotProblem(DIED, reason)

    def _discard_process(self) -> None:
        """Kill the current process, keeping what it printed. This never raises, so a bot
        can't stop its table by being hard to kill: the bot is done with the process either
        way, and one that couldn't be killed is logged and left for ``close`` to try again."""
        proc, self._process = self._process, None
        if proc is None:
            return
        try:
            proc.kill()
        except Exception:
            _log.warning("couldn't kill a process of %s; will try again at the end", self.bot, exc_info=True)
            self._unkilled.append(proc)
        self._dead_output.append(proc.output())


@contextmanager
def sandboxed(
    bots: Sequence[Path], seeds: Sequence[int], launcher: Launcher, limits: Limits = EVENT_LIMITS
) -> Iterator[list[SandboxedBot]]:
    """Start every bot at once, and kill every process on the way out, even if the table
    raises. A process that can't be killed is logged and left (see ``SandboxedBot.close``)."""
    stand_ins = [SandboxedBot(bot, seed, launcher, limits) for bot, seed in zip(bots, seeds, strict=True)]
    with ExitStack() as closing:
        for stand_in in stand_ins:
            closing.callback(stand_in.close)
        with ThreadPoolExecutor(max_workers=max(len(stand_ins), 1)) as pool:
            list(pool.map(SandboxedBot.start, stand_ins))
        yield stand_ins


def check_bot(bot: Path, launcher: Launcher | None = None, limits: Limits = EVENT_LIMITS) -> None:
    """Start the bot once, and raise BotLoadError if it doesn't get ready, or RunnerError if
    its process couldn't be launched or set up."""
    stand_in = SandboxedBot(bot, 0, launcher or LocalLauncher(output="capture"), limits)
    try:
        stand_in.start()
        if stand_in.start_failure is not None:
            raise BotLoadError(stand_in.start_failure)
    finally:
        stand_in.close()


def _now_us() -> int:
    return time.perf_counter_ns() // 1000


def _ms(us: int) -> str:
    return f"{us / 1000:g}ms"
