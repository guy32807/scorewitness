"""Shared by the commands."""

import json
from pathlib import Path
from typing import Any


class WrongUse(Exception):
    """The message is for the person at the keyboard."""


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise WrongUse(f"{path} can't be read: {e}") from None
