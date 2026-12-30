import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from scorewitness.adapters.ed25519 import Ed25519Checker, Ed25519Signer, InvalidKey
from scorewitness.adapters.files import claim_from_json
from scorewitness.adapters.openai_compatible import OpenAICompatible
from scorewitness.adapters.tape import Recorder, Tape, Tapes
from scorewitness.adapters.url4_recipes import Url4Recipes
from scorewitness.application.ports import AlteredAnswer, MissingAnswer, SourceUnavailable
from scorewitness.application.receipt import InvalidReceipt, open_receipt, receipt
from scorewitness.domain.calls import Call
from scorewitness.domain.claim import Method
from scorewitness.domain.recipe import Agree, InvalidRecipe, Recipe, Step, Take, Vote

from .world import BIG, CASES, SMALL, FakeModels, witness

URL4 = Url4Recipes()

# --- url4

INSTRUCTIONS = st.text(st.characters(codec="utf-8", exclude_categories=["Cc", "Cs"]), min_size=1, max_size=40)


@st.composite
def recipes(draw: st.DrawFn) -> Recipe:
    names = [f"step_{n}" for n in range(draw(st.integers(2, 5)))]
    steps: list[Step] = []
    for n, name in enumerate(names):
        reads = draw(st.lists(st.sampled_from(names[:n]), unique=True, max_size=3)) if n else []
        steps.append(Step(name, draw(st.sampled_from(["ollama/a-1.5b", "x/y/z"])), draw(INSTRUCTIONS), tuple(reads)))
    everyone = tuple(names)
    result = draw(st.sampled_from([Take(names[-1]), Vote(everyone), Agree(everyone, 2)]))
    return Recipe(tuple(steps), result)


@given(recipes())
def test_what_is_written_reads_back_the_same(recipe: Recipe):
    try:
        line = URL4.write(recipe)
    except InvalidRecipe:
        return  # some instructions have no url4 form, and then writing must fail and not change them
    assert "\n" not in line
    assert URL4.read(line) == recipe


def test_reads_a_line_from_the_screamingface_client():
    line = (Path(__file__).parent / "data/screamingface-pair.url4").read_text().strip()
    recipe = URL4.read(line)
    assert [(s.name, s.reads) for s in recipe.steps] == [
        ("model_1", ()),
        ("model_2", ()),
        ("synthesis_1", ("model_1", "model_2")),
    ]
    assert recipe.reducer == Take("synthesis_1")


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("(a:/m/x($input)!'P'", "isn't valid url4"),
        ("(/m/x($input)!'P')!'$a'", "needs a name"),
        ("(a:/m/x($input)!'P')!'Summarize $a'", "must be one step"),
        ("(a:/m/x($input)!'P')!/somewhere/else", "must be one step"),
        ("(a:/m/x('hello')!'P')!'$a'", "must read"),
        ("(a:'text')!'$a'", "must ask a model"),
        ("(a:/m/x?temperature=1($input)!'P')!'$a'", "must ask a model"),
        ("(a:/m/x($input)!'P', b:/m/x($input)!'P')!/scorewitness/vote?x=1", "no options"),
        ("(a:/m/x($input)!'P', b:/m/x($input)!'P')!/scorewitness/agree?needed=many", "whole number"),
        ("x" * 20_000, "at most"),
        ("(" * 5_000, "isn't valid url4"),
    ],
)
def test_refuses_what_it_does_not_fully_understand(line: str, message: str):
    with pytest.raises(InvalidRecipe, match=message):
        URL4.read(line)


def test_an_instruction_with_a_line_break_is_refused_and_not_changed():
    with pytest.raises(InvalidRecipe, match="no url4 form"):
        URL4.write(Recipe((Step("a", "m/x", "one\ntwo"),), Take("a")))


# --- tapes


def call(n: int = 0) -> Call:
    return Call("small", SMALL.prompt(CASES[n].question, {}))


async def test_a_recorded_answer_is_asked_only_once(tmp_path: Path):
    models = FakeModels()
    recorder = Recorder(models, tmp_path)
    first = await recorder.answer(call())
    assert await recorder.answer(call()) == first
    assert await Recorder(models, tmp_path).answer(call()) == first
    assert await Tape([tmp_path]).answer(call()) == first
    assert len(models.asked) == 1


async def test_a_tape_notices_a_missing_and_a_changed_answer(tmp_path: Path):
    await Recorder(FakeModels(), tmp_path / "main").answer(call())
    with pytest.raises(MissingAnswer):
        await Tape([tmp_path / "main"]).answer(call(1))
    row = json.loads((tmp_path / "main/small.jsonl").read_text())
    (tmp_path / "edited").mkdir()
    (tmp_path / "edited/x.jsonl").write_text(json.dumps(row | {"text": "ANSWER: 5"}))
    tapes = Tapes(tmp_path)
    await tapes.get("main").answer(call())
    with pytest.raises(AlteredAnswer) as e:
        await tapes.get("edited").answer(call())
    assert e.value.text == "ANSWER: 5"


# --- a model server


def server(*replies: httpx.Response | Exception) -> tuple[OpenAICompatible, list[Any]]:
    left, seen = list(replies), list[Any]()

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        reply = left.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle), base_url="http://models/v1/")
    return OpenAICompatible(client, {"small": "small:latest"}, wait=0), seen


GOOD = {
    "choices": [{"message": {"content": "ANSWER: 2"}}],
    "usage": {"prompt_tokens": 9, "completion_tokens": 3},
}


async def test_asks_with_fixed_settings_so_a_tape_has_one_meaning():
    source, seen = server(httpx.Response(200, json=GOOD))
    answer = await source.answer(call())
    assert (answer.text, answer.tokens_in, answer.tokens_out) == ("ANSWER: 2", 9, 3)
    assert (seen[0]["model"], seen[0]["temperature"], seen[0]["seed"]) == ("small:latest", 0, 7)


async def test_tries_again_after_a_passing_problem():
    source, seen = server(httpx.Response(503), httpx.ConnectError("no"), httpx.Response(200, json=GOOD))
    assert (await source.answer(call())).text == "ANSWER: 2"
    assert len(seen) == 3


@pytest.mark.parametrize(
    ("replies", "tries"),
    [
        ([httpx.Response(503)] * 3, 3),
        ([httpx.Response(401)], 1),
        ([httpx.Response(200, json={"choices": []})], 1),
        ([httpx.Response(200, text="<html>")] * 3, 3),
    ],
)
async def test_gives_up_with_one_kind_of_error(replies: list[httpx.Response], tries: int):
    source, seen = server(*replies)
    with pytest.raises(SourceUnavailable):
        await source.answer(call())
    assert len(seen) == tries


async def test_a_model_without_a_server_is_unavailable():
    source, _ = server()
    with pytest.raises(SourceUnavailable, match="No server"):
        await source.answer(Call("big", "Q"))


# --- receipts with a real key


async def signed() -> tuple[dict[str, Any], Ed25519Signer]:
    judge = witness(big=Recipe((BIG,), Take("b")))
    claim, _ = await judge.claim("big", "sums", FakeModels())
    signer = Ed25519Signer(Ed25519Signer.new_key())
    return receipt(await judge.examine(claim, FakeModels(), Method.REPLAY), signer), signer


async def test_a_receipt_can_be_checked_with_the_public_key_alone():
    envelope, signer = await signed()
    assert open_receipt(envelope, Ed25519Checker(signer.public_key))["predicate"]["verdict"] == "confirmed"


async def test_a_receipt_fails_with_another_key_or_another_content():
    envelope, signer = await signed()
    checker = Ed25519Checker(signer.public_key)
    other = Ed25519Checker(Ed25519Signer(Ed25519Signer.new_key()).public_key)
    longer = envelope | {"payload": envelope["payload"][:-4] + "AAAA"}
    for bad, key, message in [
        (envelope, other, "doesn't fit"),
        (longer, checker, "doesn't fit"),
        (envelope | {"signatures": []}, checker, "no signature"),
        (envelope | {"payloadType": "text/plain"}, checker, "another kind of content"),
        ({}, checker, "isn't a receipt"),
        (envelope | {"payload": "%"}, checker, "isn't a receipt"),
    ]:
        with pytest.raises(InvalidReceipt, match=message):
            open_receipt(bad, key)


def test_a_wrong_key_is_never_repeated_in_the_message():
    with pytest.raises(InvalidKey) as e:
        Ed25519Signer("secret-but-wrong")
    assert "secret" not in str(e.value)


@pytest.mark.parametrize("value", [{}, {"recipe": 1}, [], {"extra": 1}])
def test_a_file_that_is_no_claim_is_refused(value: Any):
    with pytest.raises((ValueError, TypeError)):
        claim_from_json(value)
