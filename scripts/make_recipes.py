"""Writes recipes.json from short descriptions, so that the lines are written by the code that reads them."""

import json
from pathlib import Path

from scorewitness.adapters.url4_recipes import Url4Recipes
from scorewitness.domain.recipe import Agree, Recipe, Reducer, Step, Take, Vote

DATA = Path(__file__).parents[1] / "src/scorewitness/data"
SOLVE = (DATA / "instruction.txt").read_text(encoding="utf-8").strip()
JUDGE = (
    "Below are a question and draft answers from other models. The drafts can be wrong. "
    "Check their steps against the question, and solve it yourself where they disagree. "
    "Then write the answer alone on the last line, in the form ANSWER: value."
)
LLAMA32, LLAMA3 = Step("llama32", "ollama/llama3.2-3b", SOLVE), Step("llama3", "ollama/llama3-8b", SOLVE)
GEMMA, DEEPSEEK = Step("gemma", "ollama/gemma-7b", SOLVE), Step("deepseek", "ollama/deepseek-r1-1.5b", SOLVE)


def panel(*steps: Step, reducer: type[Vote] | type[Agree]) -> Recipe:
    combine: Reducer = reducer(tuple(s.name for s in steps))
    return Recipe(steps, combine)


def judged(judge: str, *drafts: Step) -> Recipe:
    final = Step("final", judge, JUDGE, tuple(s.name for s in drafts))
    return Recipe((*drafts, final), Take("final"))


def single(step: Step) -> Recipe:
    return Recipe((step,), Take(step.name))


RECIPES: dict[str, tuple[str, Recipe]] = {
    "llama3.2-alone": ("Llama 3.2 alone", single(LLAMA32)),
    "deepseek-alone": ("DeepSeek R1 alone", single(DEEPSEEK)),
    "llama3-alone": ("Llama 3 alone", single(LLAMA3)),
    "gemma-alone": ("Gemma alone", single(GEMMA)),
    "vote-of-three": ("Vote of three", panel(LLAMA32, DEEPSEEK, LLAMA3, reducer=Vote)),
    "two-agree": ("Stop when two agree", panel(LLAMA32, DEEPSEEK, LLAMA3, reducer=Agree)),
    "llama3-judges": ("Llama 3 judges two drafts", judged("ollama/llama3-8b", LLAMA32, DEEPSEEK)),
    "llama3.2-judges": ("Llama 3.2 judges two drafts", judged("ollama/llama3.2-3b", LLAMA32, DEEPSEEK)),
}

if __name__ == "__main__":
    lines = {name: {"title": title, "recipe": Url4Recipes().write(r)} for name, (title, r) in RECIPES.items()}
    (DATA / "recipes.json").write_text(json.dumps(lines, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
