"""Finding the answer in a model's text, and comparing two answers."""

import re

_BOXED = re.compile(r"\\boxed\{((?:[^{}]|\{[^{}]*\})*)\}")
_TEXT = re.compile(r"\\text\{([^{}]*)\}")
# `.*` is greedy, so in "**Answer:** ANSWER: 54" the last mark on the line counts.
_MARKED = re.compile(r".*answer[ \t]*(?:\*\*)?[ \t]*[:=][ \t]*(\S[^\n]*)", re.IGNORECASE)


def normalize(text: str) -> str:
    """Case, spaces, thousands separators, currency signs and Markdown don't make an answer wrong."""
    text = re.sub(r"[*`$€\"\\\[\]]", "", _TEXT.sub(r"\1", text)).strip().lower().rstrip(".!")
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = re.sub(r"^(-?\d+)\.0+$", r"\1", text)
    return " ".join(text.split())


def extract(text: str) -> str | None:
    """The last answer that is marked as one, by `ANSWER: x` or by `\\boxed{x}`, which many models are trained to
    write. A text without either has no answer, and we don't guess."""
    found = _MARKED.findall(_BOXED.sub(r"\nANSWER: \1\n", text))
    return next((value for value in map(normalize, reversed(found)) if value), None)
