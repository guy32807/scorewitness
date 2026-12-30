"""The board. Only confirmed scores get a place, and a place is shared when the difference could be chance."""

from collections.abc import Sequence
from dataclasses import dataclass

from ..domain.claim import Verdict
from ..domain.statistics import compare, frontier, holm
from .ports import Entry
from .witness import Examination


@dataclass(frozen=True, slots=True)
class Row:
    entry: Entry
    seen: Examination
    rank: int | None
    tied_with_best: bool
    on_frontier: bool


def build_board(seen: Sequence[tuple[Entry, Examination]]) -> list[Row]:
    """Confirmed claims by score, then the rest. Rank is by score. `tied_with_best` says how seriously to take it."""
    confirmed = [(e, x) for e, x in seen if x.verdict is Verdict.CONFIRMED and x.found]
    confirmed.sort(key=lambda pair: (-pair[0].claim.score, pair[0].claim.compute_per_case, pair[0].id))
    others = [(e, x) for e, x in seen if x.verdict is not Verdict.CONFIRMED]
    if not confirmed:
        return [Row(e, x, None, False, False) for e, x in others]

    best = confirmed[0][0].claim
    against_best = {e.id: compare(best.outcomes, e.claim.outcomes).p for e, _ in confirmed[1:]}
    worse = holm(against_best)
    leading = frontier([(e.id, e.claim.score, e.claim.compute_per_case) for e, _ in confirmed])
    scores = [e.claim.score for e, _ in confirmed]
    return [Row(e, x, scores.index(e.claim.score) + 1, e.id not in worse, e.id in leading) for e, x in confirmed] + [
        Row(e, x, None, False, False) for e, x in others
    ]
