"""Reads and writes recipes as one line of url4, with OpenMined's own library for the grammar.

    one model     (answer:/ollama/llama3.2-3b($input)!'Think step by step.')!'$answer'
    a vote        (a:/ollama/x($input)!'…', b:/ollama/y($input)!'…')!/scorewitness/vote
    stop early    (a:…, b:…, c:…)!/scorewitness/agree?needed=2
    a fusion      (a:…, b:…, final:/ollama/z({input: '$input', outputs: {member_1: '$a', member_2: '$b'}})!'…')!'$final'

The last form is what the ScreamingFace client writes for a fusion, so such a line can be read as it is. Everything else
in the language is refused with a reason. A half-understood recipe would give a wrong score.
"""

import re
from collections.abc import Callable, Mapping
from urllib.parse import parse_qsl

from url4 import Url4Error, build, render
from url4.core.nodes import Binding, Expression, RelExpr, RelUrl, Source, Text

from ..domain.recipe import Agree, InvalidRecipe, Recipe, Reducer, Step, Take, Vote

MAX_LENGTH = 16_000
_NOTES = "_sf_recipe"  # the ScreamingFace client adds its own description here, which changes no answer
_WHOLE_REF = re.compile(r"\$([A-Za-z_]\w*)")
_PANEL = re.compile(r"\{\s*input:\s*'\$input'\s*,\s*outputs:\s*\{(?P<outputs>[^{}]*)\}\s*\}")
_OUTPUT = re.compile(r"\s*[A-Za-z_]\w*:\s*'\$([A-Za-z_]\w*)'\s*")


def _vote(members: tuple[str, ...], options: Mapping[str, str]) -> Reducer:
    if options:
        raise InvalidRecipe("A vote takes no options.")
    return Vote(members)


def _agree(members: tuple[str, ...], options: Mapping[str, str]) -> Reducer:
    if set(options) - {"needed"} or not options.get("needed", "2").isdecimal():
        raise InvalidRecipe("The only option here is needed, a whole number.")
    return Agree(members, int(options.get("needed", "2")))


# To add a way of combining answers: write its class in the domain, and name it here.
REDUCERS: dict[str, Callable[[tuple[str, ...], Mapping[str, str]], Reducer]] = {
    "/scorewitness/vote": _vote,
    "/scorewitness/agree": _agree,
}


class Url4Recipes:
    def read(self, text: str) -> Recipe:
        if len(text) > MAX_LENGTH:
            raise InvalidRecipe(f"A recipe has at most {MAX_LENGTH} characters.")
        try:
            tree = build(text)
        except (Url4Error, RecursionError) as e:
            raise InvalidRecipe(f"This isn't valid url4: {e}") from None
        if not isinstance(tree, Expression) or tree.intent is None or tree.broadcast or tree.params:
            raise InvalidRecipe("A recipe has the form (sources)!result.")
        steps = tuple(
            self._step(source)
            for source in tree.sources
            if not (isinstance(source, Binding | Source) and source.name == _NOTES)
        )
        return Recipe(steps, self._reducer(tree.intent, tuple(step.name for step in steps)))

    def write(self, recipe: Recipe) -> str:
        sources = tuple(
            Binding(s.name, RelExpr(f"/{s.model}", _context(s.reads), Text(s.instruction), ()), ":")
            for s in recipe.steps
        )
        match recipe.reducer:
            case Take(step):
                intent = Text(f"${step}")
            case Agree(_, needed):
                intent = RelUrl(f"/scorewitness/agree?needed={needed}")
            case Vote():
                intent = RelUrl("/scorewitness/vote")
            case _:
                raise InvalidRecipe("This way of combining answers has no url4 form.")
        try:
            return render(Expression(sources, intent, False, ()))
        except Url4Error as e:
            raise InvalidRecipe(f"This recipe has no url4 form: {e}") from None

    @staticmethod
    def _step(source: object) -> Step:
        # `a:0.0:…` is a source with a weight. Weights guide url4's own way of reading, and calls here ignore them.
        if not isinstance(source, Binding | Source) or not source.name:
            raise InvalidRecipe("Each source needs a name, such as answer:/ollama/llama3.2-3b($input)!'…'.")
        if isinstance(source, Source) and (source.budgets or source.annotations or source.expand):  # pyright: ignore[reportUnknownMemberType]
            raise InvalidRecipe(f"{source.name!r} has a budget or another option that we don't support.")
        call = source.value
        if not isinstance(call, RelExpr) or not isinstance(call.intent, Text):
            raise InvalidRecipe(f"{source.name!r} must ask a model, with a quoted instruction.")
        if call.params or "?" in call.path:
            raise InvalidRecipe(f"{source.name!r} sets options for the model, and recordings here use fixed ones.")
        return Step(source.name, call.path.lstrip("/"), str(call.intent.value), _reads(source.name, call.context))

    @staticmethod
    def _reducer(intent: object, names: tuple[str, ...]) -> Reducer:
        if isinstance(intent, Text) and (match := _WHOLE_REF.fullmatch(str(intent.value).strip())):
            return Take(match[1])
        if isinstance(intent, RelUrl):
            path, _, query = str(intent.value).partition("?")
            if path in REDUCERS:
                return REDUCERS[path](names, dict(parse_qsl(query, keep_blank_values=True)))
        raise InvalidRecipe(f"The result must be one step, such as '$answer', or one of {', '.join(REDUCERS)}.")


def _context(reads: tuple[str, ...]) -> str:
    if not reads:
        return "$input"
    outputs = ", ".join(f"member_{n}: '${name}'" for n, name in enumerate(reads, 1))
    return f"{{input: '$input', outputs: {{{outputs}}}}}"


def _reads(name: str, context: object) -> tuple[str, ...]:
    text = str(context).strip()
    if text == "$input":
        return ()
    if panel := _PANEL.fullmatch(text):
        found = [_OUTPUT.fullmatch(part) for part in panel["outputs"].split(",")]
        if all(found):
            return tuple(match[1] for match in found if match)
    raise InvalidRecipe(f"{name!r} must read $input, or $input with the outputs of earlier steps.")
