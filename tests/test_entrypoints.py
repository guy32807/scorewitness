"""The outside, with the real benchmark, the real recordings and the real ledger."""

import json
import logging
from dataclasses import asdict
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest

from scorewitness.adapters.ed25519 import Ed25519Checker, Ed25519Signer
from scorewitness.application.receipt import open_receipt
from scorewitness.bootstrap import DATA, Services, Settings, build
from scorewitness.entrypoints import cli
from scorewitness.entrypoints.http.app import create_app, openapi, serve_web
from scorewitness.entrypoints.http.telemetry import JsonLines

KEY = Ed25519Signer.new_key()
EXPECTED = {
    "broken-rounded-up": ("contradicted", "inconsistent_claim"),
    "broken-better-results": ("contradicted", "different_outcomes"),
    "broken-hidden-cost": ("contradicted", "different_compute"),
    "broken-edited-answers": ("contradicted", "altered_answers"),
    "broken-other-questions": ("not_checkable", "other_benchmark_version"),
    "broken-no-evidence": ("not_checkable", "missing_answers"),
}


@pytest.fixture(scope="module")
def services() -> Services:
    return build(Settings.model_validate({"signing_key": KEY}))


@pytest.fixture
async def http(services: Services):
    transport = httpx.ASGITransport(create_app(services), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_the_board_ranks_every_honest_claim_and_no_broken_one(http: httpx.AsyncClient):
    rows = (await http.get("/api/board")).json()["rows"]
    ranked = [r for r in rows if r["rank"]]
    assert len(ranked) == len(json.loads((DATA / "recipes.json").read_text()))
    assert all(r["flaw"] is None and r["examination"]["verdict"] == "confirmed" for r in ranked)
    scores = [r["examination"]["found"]["score"] for r in ranked]
    assert scores == sorted(scores, reverse=True)
    found = {
        r["id"]: (r["examination"]["verdict"], r["examination"]["findings"][0]["problem"])
        for r in rows
        if not r["rank"]
    }
    assert found == EXPECTED


async def test_a_claim_comes_with_a_receipt_that_the_published_key_accepts(http: httpx.AsyncClient):
    claim = (await http.get("/api/claims/two-agree")).json()
    keys = (await http.get("/.well-known/scorewitness-keys.json")).json()["keys"]
    signer = Ed25519Signer(KEY)
    assert keys == [signer.jwk]
    content = open_receipt(claim["receipt"], Ed25519Checker(signer.public_key))
    assert content["predicate"]["recipe"] == claim["claim"]["recipe"]
    assert claim["recipe"]["result"] == "agree"
    assert len(claim["cases"]) == 100


async def test_a_case_shows_what_was_said(http: httpx.AsyncClient):
    case = (await http.get("/api/claims/llama3-judges/cases/money-01")).json()
    assert [s["step"] for s in case["said"]] == ["llama32", "deepseek", "final"]
    assert case["correct"] in (True, False)


async def test_an_edited_answer_is_pointed_out(http: httpx.AsyncClient):
    claim = (await http.get("/api/claims/broken-edited-answers")).json()
    name = claim["examination"]["findings"][0]["cases"][0]
    case = (await http.get(f"/api/claims/broken-edited-answers/cases/{name}")).json()
    assert [s["altered"] for s in case["said"]] == [True]
    assert case["correct"] is None


async def test_a_visitor_can_score_a_recipe_and_have_the_claim_witnessed(http: httpx.AsyncClient):
    known = (await http.get("/api/claims/vote-of-three")).json()["claim"]
    scored = (await http.post("/api/evaluate", json={"recipe": known["recipe"]})).json()
    assert scored["claim"] == known
    again = (await http.post("/api/witness", json=known)).json()
    assert again["examination"]["verdict"] == "confirmed"
    better = known | {"score": 1.0}
    assert (await http.post("/api/witness", json=better)).json()["examination"]["verdict"] == "contradicted"


@pytest.mark.parametrize(
    ("forgery", "fails"),
    [
        (None, ["hardware"]),
        ("score", ["signature", "hardware"]),
        ("key", ["hardware", "keys"]),
        # Without protected hardware, anybody can write such evidence. So this one check carries all the trust.
        ("evidence", ["hardware"]),
    ],
)
async def test_each_forgery_of_the_example_fails_where_it_should(
    http: httpx.AsyncClient, forgery: str | None, fails: list[str]
):
    reply = await http.get("/api/sealed/example", params={"forgery": forgery} if forgery else {})
    found = reply.json()
    assert [c["name"] for c in found["checks"] if not c["passed"]] == fails
    assert (found["released"]["score"] == 1) == bool(forgery)


@pytest.mark.parametrize(
    ("method", "path", "body", "status", "says"),
    [
        ("GET", "/api/claims/nothing", None, 404, "no claim"),
        ("GET", "/api/claims/two-agree/cases/nothing", None, 404, "no case"),
        ("GET", "/api/sealed/example?forgery=luck", None, 422, "isn't valid"),
        ("GET", "/nothing", None, 404, "Not Found"),
        ("POST", "/api/evaluate", {"recipe": "hello"}, 422, "form"),
        ("POST", "/api/evaluate", {"recipe": "(a:/ollama/other($input)!'P')!'$a'"}, 422, "don't know the model"),
        ("POST", "/api/evaluate", {"recipe": "(a:/ollama/llama3-8b($input)!'P')!'$a'"}, 422, "aren't recorded"),
        ("POST", "/api/evaluate", {"recipe": 5}, 422, "isn't valid"),
        ("POST", "/api/evaluate", {"recipe": "x" * 70_000}, 413, "at most"),
        ("POST", "/api/witness", {"recipe": "x"}, 422, "isn't valid"),
    ],
)
async def test_every_error_has_the_same_form(
    http: httpx.AsyncClient, method: str, path: str, body: Any, status: int, says: str
):
    reply = await http.request(method, path, json=body)
    assert reply.status_code == status
    assert reply.headers["content-type"] == "application/problem+json"
    assert says in reply.json()["detail"]
    assert reply.json()["trace"] == reply.headers["x-trace-id"]


async def test_an_unexpected_error_tells_the_client_nothing_about_the_inside(
    services: Services, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    async def fails(_: object) -> None:
        raise RuntimeError("secret detail")

    monkeypatch.setattr(Services, "board", fails)
    transport = httpx.ASGITransport(create_app(services), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        reply = await client.get("/api/board")
    assert reply.status_code == 500
    assert "secret" not in reply.text
    assert reply.json()["trace"] in str([r.__dict__ for r in caplog.records])


async def test_a_given_trace_id_is_kept_and_the_page_is_locked_down(http: httpx.AsyncClient):
    trace = "0af7651916cd43dd8448eb211c80319c"
    reply = await http.get("/healthz", headers={"traceparent": f"00-{trace}-b7ad6b7169203331-01"})
    assert reply.headers["x-trace-id"] == trace
    assert "default-src 'none'" in reply.headers["content-security-policy"]
    assert (await http.get("/healthz", headers={"traceparent": "junk"})).headers["x-trace-id"] != trace


async def test_works_without_a_key_and_says_so():
    app = create_app(build(Settings(signing_key=None)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
        ready = await client.get("/readyz")
        assert (ready.status_code, ready.json()["receipts"]) == (200, "unsigned")
        assert (await client.get("/api/claims/two-agree")).json()["receipt"]["signatures"] == []
        assert (await client.get("/.well-known/scorewitness-keys.json")).json() == {"keys": []}


async def test_can_serve_the_web_page_beside_the_api(services: Services, tmp_path: Path):
    (tmp_path / "index.html").write_text("<p>hello")
    app = create_app(services)
    serve_web(app, str(tmp_path))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
        assert (await client.get("/")).text == "<p>hello"
        assert (await client.get("/api/ingredients")).status_code == 200


def test_the_written_api_description_is_up_to_date(services: Services):
    written = Path(__file__).parents[1] / "docs/openapi.json"
    assert written.read_text() == openapi(services), "run: scorewitness openapi > docs/openapi.json"


# --- the command line


def test_the_board_on_the_command_line(capsys: pytest.CaptureFixture[str]):
    assert cli.main(["board"]) == 0
    out = capsys.readouterr().out
    assert "two-agree" in out
    assert "not_checkable" in out


@pytest.mark.parametrize(
    ("name", "code"), [("two-agree", 0), ("broken-rounded-up", 1), ("broken-no-evidence", 3), ("nothing", 2)]
)
def test_the_exit_code_tells_the_verdict(name: str, code: int, capsys: pytest.CaptureFixture[str]):
    assert cli.main(["verify", name]) == code


def test_evaluate_verify_and_check_fit_together(
    services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setenv("SCOREWITNESS_SIGNING_KEY", KEY)
    claim = services.by_id["gemma-alone"].claim
    assert cli.main(["evaluate", claim.recipe]) == 0
    printed = capsys.readouterr().out
    assert json.loads(printed) == asdict(claim)

    file, receipt = tmp_path / "claim.json", tmp_path / "receipt.json"
    file.write_text(printed)
    assert cli.main(["verify", str(file), "--receipt", str(receipt)]) == 0
    assert cli.main(["check", str(receipt), "--key", Ed25519Signer(KEY).public_key]) == 0
    assert '"verdict": "confirmed"' in capsys.readouterr().out
    assert cli.main(["check", str(receipt), "--key", Ed25519Signer(Ed25519Signer.new_key()).public_key]) == 1


def test_wrong_use_gives_a_sentence_and_no_stack_trace(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    bad = tmp_path / "bad.json"
    bad.write_text("[]")
    assert cli.main(["verify", str(bad)]) == 2
    bad.write_text("{")
    assert cli.main(["verify", str(bad)]) == 2
    assert cli.main(["check", str(bad), "--key", "short"]) == 2
    assert cli.main(["evaluate", "gibberish"]) == 3
    assert cli.main(["verify", "two-agree", "--fresh", "--server", "http://127.0.0.1:9/v1/"]) == 3
    assert "Traceback" not in capsys.readouterr().err


def test_a_new_key_works(capsys: pytest.CaptureFixture[str]):
    assert cli.main(["new-key"]) == 0
    private, public = (line.split()[-1] for line in capsys.readouterr().out.splitlines())
    assert Ed25519Signer(private).public_key == public


def test_a_fresh_run_asks_the_server_and_names_its_method(
    services: Services, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    benchmark = services.benchmarks.all()[0]

    def always_right(request: httpx.Request) -> httpx.Response:
        prompt = json.loads(request.content)["messages"][0]["content"]
        case = next(c for c in benchmark.cases if c.question in prompt)
        message = {"content": f"ANSWER: {case.expected}"}
        usage = {"prompt_tokens": 1, "completion_tokens": 1}
        return httpx.Response(200, json={"choices": [{"message": message}], "usage": usage})

    client = partial(httpx.AsyncClient, transport=httpx.MockTransport(always_right))
    monkeypatch.setattr(cli.httpx, "AsyncClient", client)
    # The recorded run was far from perfect, so a server that is always right contradicts it.
    assert cli.main(["verify", "llama3.2-alone", "--fresh"]) == 1
    out, progress = capsys.readouterr()
    assert "contradicted (fresh)" in out
    assert "found       100.0%" in out
    assert "100 of 100 asked" in progress


def test_the_log_is_json_with_the_trace():
    record = logging.LogRecord("scorewitness", logging.INFO, "", 0, "request", None, None)
    record.fields = {"trace": "abc", "status": 200}
    line = json.loads(JsonLines().format(record))
    assert (line["event"], line["trace"], line["status"]) == ("request", "abc", 200)
