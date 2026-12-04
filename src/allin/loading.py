"""Find the Bot class in a bot file. This module must not import PokerKit, because the
harness uses it inside the sandbox where PokerKit isn't installed."""

from __future__ import annotations

import importlib.util
import itertools
import sys
from pathlib import Path

from allin.bot import Bot


class BotLoadError(Exception):
    """A bot file, or an opponent name, couldn't be used."""


_counter = itertools.count()


def load_bot_class(path: str | Path) -> type[Bot]:
    """Import a bot file and return the one Bot subclass it defines.
    The file's folder goes on the import path, so the bot can import files beside it."""
    path = Path(path).resolve()
    if not path.is_file():
        raise BotLoadError(f"{path} doesn't exist")
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(f"_allin_bot_{next(_counter)}", path)
    if spec is None or spec.loader is None:
        raise BotLoadError(f"{path.name} isn't a .py file")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    classes = [
        value
        for value in vars(module).values()
        if isinstance(value, type) and issubclass(value, Bot) and value.__module__ == module.__name__
    ]
    if not classes:
        raise BotLoadError(f"{path.name} has no Bot subclass. Define one, e.g. class MyBot(Bot).")
    if len(classes) > 1:
        names = ", ".join(cls.__name__ for cls in classes)
        raise BotLoadError(f"{path.name} has more than one Bot subclass ({names}). Keep one.")
    return classes[0]
