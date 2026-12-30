"""Writes the benchmark. Each right answer is computed, and none is typed in or asked from a model.

    uv run python scripts/make_benchmark.py

The seed is fixed, so everybody who runs this gets the same file and the same fingerprint.
"""

import json
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from pathlib import Path
from random import Random

OUT = Path(__file__).parents[1] / "src/scorewitness/data/benchmarks/everyday-100.json"
NAMES = ["Amara", "Bruno", "Chloe", "Diego", "Elif", "Farah", "Goran", "Hana", "Ivan", "Jun", "Kofi", "Lena"]


def money(r: Random) -> tuple[str, str]:
    a, b = r.sample(["notebooks", "pens", "folders", "candles", "mugs", "plants"], 2)
    na, nb, pa, pb = r.randint(3, 9), r.randint(2, 8), r.randint(2, 14), r.randint(3, 17)
    off = r.choice([5, 8, 10, 12])
    paid = ((na * pa + nb * pb) // 50 + 1) * 50
    who = r.choice(NAMES)
    return (
        f"{who} buys {na} {a} at ${pa} each and {nb} {b} at ${pb} each. A voucher takes ${off} off the total. "
        f"{who} pays with ${paid}. How many dollars of change does {who} get? Answer with a number.",
        str(paid - (na * pa + nb * pb - off)),
    )


def calendar(r: Random) -> tuple[str, str]:
    start = date(2027, 1, 1) + timedelta(days=r.randrange(365))
    first, back = r.randint(9, 40), r.randint(2, 8)
    end = start + timedelta(days=first - back)
    return (
        f"Today is a {start:%A}. A parcel was due {first} days from today, but it will come {back} days earlier than "
        f"that. On which day of the week will it come? Answer with the name of the day.",
        f"{end:%A}",
    )


def order(r: Random) -> tuple[str, str]:
    line = r.sample(NAMES, 5)  # from the tallest to the shortest
    facts = [f"{line[i]} is taller than {line[i + 1]}." for i in range(4)]
    r.shuffle(facts)
    place, word = r.choice([(1, "second tallest"), (2, "third tallest"), (3, "fourth tallest")])
    return f"{' '.join(facts)} Who is the {word} of the five? Answer with a name.", line[place]


def swaps(r: Random) -> tuple[str, str]:
    people = r.sample(NAMES, 4)
    things = r.sample(["red", "blue", "green", "yellow", "white", "black"], 4)
    holds = dict(zip(people, things, strict=True))
    start = ", ".join(f"{p} has the {t} ball" for p, t in holds.items())
    moves: list[str] = []
    for _ in range(r.randint(3, 4)):
        x, y = r.sample(people, 2)
        holds[x], holds[y] = holds[y], holds[x]
        moves.append(f"{x} and {y} swap balls.")
    who = r.choice(people)
    question = f"Which colour is {who}'s ball now? Answer with a colour."
    return f"At first, {start}. Then {' Then '.join(moves)} {question}", holds[who]


def stock(r: Random) -> tuple[str, str]:
    boxes, each = r.randint(4, 12), r.choice([6, 8, 12, 15, 24])
    broken, sold = r.randint(2, 9), r.randint(10, 20)
    more = r.randint(2, 4)
    return (
        f"A shop has {boxes} boxes with {each} glasses in each. {broken} glasses are broken and thrown away. The shop "
        f"sells {sold} glasses, and then gets {more} more full boxes of the same kind. How many glasses does it have "
        "now? Answer with a number.",
        str((boxes + more) * each - broken - sold),
    )


FAMILIES: dict[str, Callable[[Random], tuple[str, str]]] = {
    "money": money,
    "calendar": calendar,
    "order": order,
    "swaps": swaps,
    "stock": stock,
}


def cases() -> Iterator[dict[str, str]]:
    for family, make in FAMILIES.items():
        r = Random(f"scorewitness-{family}")
        for n in range(1, 21):
            question, expected = make(r)
            yield {"id": f"{family}-{n:02}", "family": family, "question": question, "expected": expected}


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    benchmark = {"id": "everyday-100", "title": "Everyday reasoning, 100 questions", "cases": list(cases())}
    OUT.write_text(json.dumps(benchmark, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {OUT.name}")
