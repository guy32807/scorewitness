"""How much a score can be trusted, and whether two scores really differ. Exact methods, no approximations by a normal
curve, because benchmarks for research are often small."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import comb, sqrt

Z95 = 1.959963984540054


@dataclass(frozen=True, slots=True)
class Interval:
    low: float
    high: float


def wilson(correct: int, total: int) -> Interval:
    """The 95% interval for a share. Unlike the textbook formula, it behaves near 0% and 100%."""
    if total <= 0 or not 0 <= correct <= total:
        raise ValueError("The number of right answers must lie between 0 and the number of cases.")
    p, z2 = correct / total, Z95**2
    middle = (p + z2 / (2 * total)) / (1 + z2 / total)
    half = Z95 * sqrt(p * (1 - p) / total + z2 / (4 * total**2)) / (1 + z2 / total)
    return Interval(max(0.0, middle - half), min(1.0, middle + half))


@dataclass(frozen=True, slots=True)
class Comparison:
    """Two runs over the same cases. Only the cases where they differ say anything about which one is better."""

    only_first: int
    only_second: int
    p: float


def compare(first: str, second: str) -> Comparison:
    """McNemar's exact test: if both were equally good, how often would the split be at least this uneven?"""
    if len(first) != len(second):
        raise ValueError("Both runs must cover the same cases.")
    a = sum(x == "1" and y == "0" for x, y in zip(first, second, strict=True))
    b = sum(x == "0" and y == "1" for x, y in zip(first, second, strict=True))
    n = a + b
    tail = sum(comb(n, k) for k in range(min(a, b) + 1)) / 2**n
    return Comparison(a, b, min(1.0, 2 * tail))


def holm(p_values: Mapping[str, float], level: float = 0.05) -> set[str]:
    """Which differences still count after making several comparisons. With enough of them, one looks real by chance."""
    kept: set[str] = set()
    for position, (name, p) in enumerate(sorted(p_values.items(), key=lambda item: item[1])):
        if p > level / (len(p_values) - position):
            break
        kept.add(name)
    return kept


def frontier(points: Sequence[tuple[str, float, float]]) -> set[str]:
    """The names for which nothing else is at least as good and at least as cheap, and better in one of the two.
    A point is (name, score, cost)."""
    return {
        name
        for name, score, cost in points
        if not any(s >= score and c <= cost and (s > score or c < cost) for _, s, c in points)
    }
