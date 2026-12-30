"""Double-blind runs. Most tests here try to cheat."""

import json
import logging
import threading
import time
from base64 import b64decode, b64encode
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path, PurePath
from typing import Any

import httpx
import jwt
import pytest
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from hypothesis import given
from hypothesis import strategies as st

from scorewitness.adapters import sealing
from scorewitness.adapters.attestation import (
    AUDIENCE,
    ISSUER,
    AnyEvidence,
    ConfidentialSpaceAttestor,
    ConfidentialSpaceReader,
    SoftwareAttestor,
)
from scorewitness.adapters.ed25519 import Ed25519Checkers, Ed25519Signer
from scorewitness.adapters.llama_server import LlamaServer
from scorewitness.adapters.sealing import SealingKey, seal
from scorewitness.application.ports import AnswerSource, SourceUnavailable
from scorewitness.application.receipt import InvalidReceipt
from scorewitness.application.sealed_receipt import (
    InvalidEvidence,
    check_sealed_receipt,
    terms_from_json,
    write_sealed_receipt,
)
from scorewitness.application.sealed_run import CannotOpen, Finished, Refused
from scorewitness.bootstrap import EnclaveSettings, build_enclave
from scorewitness.domain.benchmark import Benchmark, Case
from scorewitness.domain.calls import Answer, Call
from scorewitness.domain.evaluation import CaseResult, Evaluation
from scorewitness.domain.sealed import (
    EnclaveKeys,
    Evidence,
    InvalidTerms,
    ReleaseRule,
    Role,
    Terms,
    TooFewCases,
    appraise,
    commitment,
    failed,
    release,
)
from scorewitness.entrypoints import cli
from scorewitness.entrypoints.http.enclave import create_enclave_app

SECRET = "quokka"  # appears in every private question, and must never come out
WORKLOAD = "sha256:" + "ab" * 32
EVALUATOR, OWNER, ENCLAVE = (Ed25519Signer(Ed25519Signer.new_key()) for _ in range(3))
AT = datetime(2027, 1, 2, 3, 4, 5, tzinfo=UTC)


def terms(**change: Any) -> Terms:
    plain = Terms(
        title="Practice run",
        evaluator=EVALUATOR.public_key,
        model_owner=OWNER.public_key,
        benchmark="1" * 64,
        model="2" * 64,
        workload=WORKLOAD,
        instruction="Solve.",
        release=ReleaseRule(min_cases=4, min_family=2),
    )
    return replace(plain, **change)


# --- what may come out


def run_with(
    sizes: dict[str, int], right: Callable[[int], bool] = lambda n: n % 2 == 0
) -> tuple[Evaluation, Benchmark]:
    cases = [Case(f"{family}{n}", family, "Q", "A") for family, size in sizes.items() for n in range(size)]
    results = tuple(CaseResult(c.id, "", right(n), 0, ()) for n, c in enumerate(cases))
    return Evaluation(results), Benchmark("b", "B", tuple(cases))


def test_too_few_questions_give_no_result():
    with pytest.raises(TooFewCases):
        release(*run_with({"a": 3}), ReleaseRule(min_cases=4, min_family=2))


def test_the_total_never_gives_a_hidden_family_away():
    # Only c is too small. But a and b shown next to the total would show c as well, so b is hidden with it.
    found = release(*run_with({"a": 20, "b": 10, "c": 3}), ReleaseRule(min_cases=10, min_family=5))
    assert [f.name for f in found.families] == ["a"]
    assert found.withheld == 2


@given(st.dictionaries(st.text(min_size=1, max_size=3), st.integers(1, 30), min_size=1, max_size=6), st.integers(2, 12))
def test_what_is_hidden_is_nothing_or_large_enough(sizes: dict[str, int], least: int):
    found = release(*run_with(sizes), ReleaseRule(min_cases=2, min_family=least)) if sum(sizes.values()) > 1 else None
    if found:
        hidden = found.cases - sum(f.cases for f in found.families)
        assert all(f.cases >= least for f in found.families)
        assert hidden == 0 or hidden >= least or not found.families


def test_families_can_stay_private():
    found = release(*run_with({"a": 20}), ReleaseRule(min_cases=2, min_family=2, families=False))
    assert (found.families, found.withheld) == ((), 1)


def test_a_commitment_hides_what_can_be_guessed():
    content = b"yes"
    assert commitment(b"a" * 32, content) != commitment(b"b" * 32, content)
    with pytest.raises(ValueError, match="32 bytes"):
        commitment(b"short", content)


@pytest.mark.parametrize(
    "change",
    [
        {"title": "Other"},
        {"benchmark": "3" * 64},
        {"model": "3" * 64},
        {"workload": "other"},
        {"instruction": "Guess."},
        {"release": ReleaseRule(min_cases=2, min_family=2)},
    ],
)
def test_an_approval_covers_every_word_of_the_terms(change: dict[str, Any]):
    assert terms(**change).approval != terms().approval


def test_one_side_cannot_play_both():
    with pytest.raises(InvalidTerms):
        terms(evaluator=OWNER.public_key)


@pytest.mark.parametrize(
    "bad",
    [None, [], {}, {"title": "x"}, asdict(terms()) | {"title": 5}, asdict(terms()) | {"release": {"min_cases": 1}}],
)
def test_terms_from_outside_are_checked(bad: Any):
    with pytest.raises(InvalidTerms):
        terms_from_json(bad)
    assert terms_from_json(asdict(terms())) == terms()


# --- encryption

KEY = SealingKey()


@pytest.mark.parametrize("size", [0, 1, 15, 16, 17, 31, 32, 33, 160])
def test_opens_what_was_sealed(size: int, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sealing, "CHUNK", 16)
    content = bytes(range(256))[:size]
    sealed = b"".join(seal(BytesIO(content), KEY.public_key, b"terms"))
    assert b"".join(KEY.open(BytesIO(sealed), b"terms")) == content


def test_a_sealed_part_cannot_be_changed_in_any_way(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sealing, "CHUNK", 16)
    blocks = list(seal(BytesIO(b"x" * 48), KEY.public_key, b"terms"))
    head, first, second, third = blocks
    flipped = bytes([third[0] ^ 1]) + third[1:]
    for name, bad in {
        "cut off at a chunk": [head, first, second],
        "cut off inside": [head, first, second[:-3]],
        "chunks swapped": [head, second, first, third],
        "a chunk twice": [head, first, first, second, third],
        "one bit": [head, first, second, flipped],
        "more at the end": [*blocks, b"!"],
        "no content": [head],
        "nothing": [],
        "a huge length": [b"\xff" * 4 + head],
    }.items():
        with pytest.raises(CannotOpen):
            pytest.fail(f"{name}: {b''.join(KEY.open(BytesIO(b''.join(bad)), b'terms'))!r}")


def test_a_sealed_part_opens_only_for_its_enclave_and_its_terms():
    sealed = b"".join(seal(BytesIO(b"private"), KEY.public_key, b"terms"))
    for key, context in ((SealingKey(), b"terms"), (KEY, b"other terms")):
        with pytest.raises(CannotOpen):
            list(key.open(BytesIO(sealed), context))


# --- evidence

RSA = rsa.generate_private_key(public_exponent=65537, key_size=2048)
GOOGLE = {"keys": [json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(RSA.public_key())) | {"kid": "k1", "alg": "RS256"}]}


def token(key: rsa.RSAPrivateKey = RSA, **change: Any) -> str:
    """The claims that Google documents for Confidential Space, signed by a key of our own."""
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": AT - timedelta(minutes=5),
        "exp": AT + timedelta(minutes=55),
        "eat_nonce": "the-binding",
        "hwmodel": "GCP_AMD_SEV",
        "swname": "CONFIDENTIAL_SPACE",
        "secboot": True,
        "dbgstat": "disabled-since-boot",
        "submods": {"container": {"image_digest": WORKLOAD}},
    }
    return jwt.encode(claims | change, key, algorithm="RS256", headers={"kid": "k1"})


def problems(evidence: str) -> list[str]:
    found = ConfidentialSpaceReader(GOOGLE).read(evidence, AT)
    return [c.name for c in failed(appraise(found, binding="the-binding", workload=WORKLOAD))]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({}, []),
        ({"eat_nonce": ["the-binding", "more"]}, []),
        ({"dbgstat": "enabled"}, ["debug"]),
        ({"secboot": False}, ["hardware"]),
        ({"swname": "GCE"}, ["hardware"]),
        ({"eat_nonce": "another"}, ["keys"]),
        ({"eat_nonce": []}, ["keys"]),
        ({"submods": {"container": {"image_digest": "sha256:other"}}}, ["workload"]),
        ({"submods": {}, "dbgstat": "enabled"}, ["debug", "workload"]),
    ],
)
def test_names_every_reason_not_to_trust_an_enclave(change: dict[str, Any], expected: list[str]):
    assert problems(token(**change)) == expected


@pytest.mark.parametrize(
    "bad",
    [
        token(rsa.generate_private_key(public_exponent=65537, key_size=2048)),
        token(iss="https://example.com"),
        token(aud="another-service"),
        token(exp=AT - timedelta(minutes=1)),
        token(iat=AT + timedelta(hours=1), exp=AT + timedelta(hours=2)),
        jwt.encode({"iss": ISSUER, "aud": AUDIENCE}, "x" * 32, algorithm="HS256", headers={"kid": "k1"}),
        "not a token",
    ],
)
def test_refuses_evidence_that_google_did_not_sign_or_that_was_not_valid(bad: str):
    with pytest.raises(InvalidEvidence):
        ConfidentialSpaceReader(GOOGLE).read(bad, AT)


async def test_asks_the_launcher_for_a_token_with_our_binding():
    seen: list[Any] = []

    def launcher(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, text="a.b.c\n")

    attestor = ConfidentialSpaceAttestor(transport=httpx.MockTransport(launcher))
    assert await attestor.evidence("the-binding") == "a.b.c"
    assert seen == [("/v1/token", {"audience": AUDIENCE, "token_type": "OIDC", "nonces": ["the-binding"]})]


async def test_software_proves_nothing_unless_somebody_accepts_that():
    raw = await SoftwareAttestor(WORKLOAD).evidence("b")
    found = AnyEvidence().read(raw, AT)
    assert [c.name for c in failed(appraise(found, binding="b", workload=WORKLOAD))] == ["hardware"]
    assert not failed(appraise(found, binding="b", workload=WORKLOAD, allow_software=True))
    with pytest.raises(InvalidEvidence):
        AnyEvidence().read("software.%%%", AT)


def test_a_nonce_from_outside_cannot_smuggle_in_other_keys():
    real, false = EnclaveKeys("seal", "sign"), EnclaveKeys("false", "keys")
    # The caller picks the nonce. Even the finished binding of false keys as a nonce doesn't end up in the evidence.
    assert real.binding(false.binding("n")) != false.binding("n")


# --- receipts


def finished(**change: Any) -> Finished:
    agreed = terms()
    keys = EnclaveKeys("sealing key", ENCLAVE.public_key)
    approvals = {
        Role.EVALUATOR: EVALUATOR.sign(agreed.approval).value,
        Role.MODEL_OWNER: OWNER.sign(agreed.approval).value,
    }
    released = release(*run_with({"a": 10, "b": 10}), agreed.release)
    evidence = token(eat_nonce=keys.binding("n"))
    return replace(Finished(agreed, approvals, released, keys, "n", evidence, AT, AT), **change)


def bad_checks(envelope: dict[str, Any], **options: Any) -> list[str]:
    found = check_sealed_receipt(envelope, AnyEvidence(GOOGLE), Ed25519Checkers(), **options)
    return [c.name for c in failed(found.checks)]


def test_a_receipt_is_trusted_from_the_hardware_down_to_the_score():
    assert bad_checks(write_sealed_receipt(finished(), ENCLAVE), workload=WORKLOAD) == []


def test_a_receipt_that_somebody_made_at_home_is_noticed():
    own = Ed25519Signer(Ed25519Signer.new_key())
    keys = EnclaveKeys("sealing key", own.public_key)
    # Real evidence of a real enclave, next to a key that the enclave never had.
    assert bad_checks(write_sealed_receipt(finished(keys=keys), own)) == ["keys"]
    # The enclave's key is named, but somebody else signed.
    assert bad_checks(write_sealed_receipt(finished(), own)) == ["signature"]


def test_a_receipt_needs_both_approvals_of_exactly_these_terms():
    other = finished(terms=terms(instruction="Guess."))
    assert bad_checks(write_sealed_receipt(other, ENCLAVE)) == ["approvals"]


def test_a_receipt_for_other_code_than_i_checked_is_refused():
    assert bad_checks(write_sealed_receipt(finished(), ENCLAVE), workload="sha256:mine") == ["workload", "terms"]


def test_evidence_from_another_time_or_without_reach_of_google_is_not_accepted(monkeypatch: pytest.MonkeyPatch):
    late = finished(finished=AT + timedelta(days=1))
    assert bad_checks(write_sealed_receipt(late, ENCLAVE)) == ["evidence"]

    def offline(*_: Any, **__: Any) -> httpx.Response:
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", offline)
    found = check_sealed_receipt(write_sealed_receipt(finished(), ENCLAVE), AnyEvidence(), Ed25519Checkers())
    assert "can't be fetched" in failed(found.checks)[0].message
    monkeypatch.setattr(
        httpx, "get", lambda url, **_: httpx.Response(200, json=GOOGLE, request=httpx.Request("GET", url))
    )
    assert check_sealed_receipt(write_sealed_receipt(finished(), ENCLAVE), AnyEvidence(), Ed25519Checkers()).trusted


def test_a_changed_score_breaks_the_signature():
    envelope = write_sealed_receipt(finished(), ENCLAVE)
    content = b64decode(envelope["payload"]).replace(b'"correct":10,', b'"correct":19,')
    assert content != b64decode(envelope["payload"])
    assert bad_checks(envelope | {"payload": b64encode(content).decode()}) == ["signature"]


@pytest.mark.parametrize(
    "bad", [{}, {"payloadType": "application/vnd.in-toto+json", "payload": b64encode(b"{}").decode()}]
)
def test_something_else_than_a_receipt_is_refused(bad: dict[str, Any]):
    with pytest.raises(InvalidReceipt):
        bad_checks(bad)


# --- everything together, over a real connection


class FakeRuntime:
    """Checks that it got the real weights, and answers half of the questions right."""

    def __init__(self) -> None:
        self.weights: list[bytes] = []
        self.fails_with: Exception | None = None

    @asynccontextmanager
    async def running(self, weights: PurePath) -> AsyncIterator[AnswerSource]:
        self.weights.append(Path(weights).read_bytes())  # noqa: ASYNC240
        yield self

    async def answer(self, call: Call) -> Answer:
        if self.fails_with:
            raise self.fails_with
        n = int(call.prompt.split("#")[1].split()[0])
        return Answer(f"The {SECRET} says so. ANSWER: {n if n % 2 else 'wrong'}", 5, 5)


@pytest.fixture
def runtime() -> FakeRuntime:
    return FakeRuntime()


@pytest.fixture
def enclave_url(tmp_path: Path, runtime: FakeRuntime) -> Iterator[str]:
    settings = EnclaveSettings(
        platform="software", workload=WORKLOAD, incoming=tmp_path / "in", opened=tmp_path / "shm", max_model_mb=1
    )
    server = uvicorn.Server(
        uvicorn.Config(create_enclave_app(build_enclave(settings, runtime)), port=0, log_level="error")
    )
    thread = threading.Thread(target=server.run)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join()


class Sides:
    """The files of both sides, and the commands that they type."""

    def __init__(self, folder: Path, url: str, capsys: pytest.CaptureFixture[str]):
        self.folder, self.url, self._capsys = folder, url, capsys
        cases = [
            {"id": f"c{n}", "family": "even" if n % 2 else "odd", "question": f"#{n} {SECRET}?", "expected": str(n)}
            for n in range(20)
        ]
        self.files = {Role.EVALUATOR: folder / "questions.json", Role.MODEL_OWNER: folder / "model.gguf"}
        self.files[Role.EVALUATOR].write_text(json.dumps({"id": "private", "title": "Private", "cases": cases}))
        self.files[Role.MODEL_OWNER].write_bytes(b"GGUF" + bytes(300_000))
        self.keys: dict[Role, Path] = {}
        fields: dict[str, Any] = {}
        for role, field in ((Role.EVALUATOR, "benchmark"), (Role.MODEL_OWNER, "model")):
            private = Ed25519Signer.new_key()
            self.keys[role] = folder / f"{role.value}.key"
            self.keys[role].write_text(private)
            fields[role.value] = Ed25519Signer(private).public_key
            fields[field] = self.run("prepare", role.value, str(self.files[role]))[1].strip()
        self.terms = folder / "terms.json"
        self.write_terms(**fields)

    def write_terms(self, **change: Any) -> None:
        old = json.loads(self.terms.read_text()) if self.terms.exists() else asdict(terms())
        self.terms.write_text(json.dumps(old | change))

    def run(self, *arguments: str) -> tuple[int, str]:
        code = cli.main(["sealed", *arguments])
        out, err = self._capsys.readouterr()
        return code, out + err

    def join(self, role: Role, *more: str) -> tuple[int, str]:
        paths = (str(self.files[role]), "--terms", str(self.terms), "--key", str(self.keys[role]))
        return self.run("join", role.value, *paths, "--enclave", self.url, *(more or ("--allow-software",)))

    def wait(self) -> tuple[int, str]:
        receipt = str(self.folder / "receipt.json")
        return self.run("wait", "--terms", str(self.terms), "--enclave", self.url, "--receipt", receipt)

    @property
    def run_url(self) -> str:
        return f"{self.url}/v1/runs/{terms_from_json(json.loads(self.terms.read_text())).fingerprint}"


@pytest.fixture
def sides(tmp_path: Path, enclave_url: str, capsys: pytest.CaptureFixture[str]) -> Sides:
    return Sides(tmp_path, enclave_url, capsys)


def test_two_sides_get_a_score_and_no_secret_comes_out(
    sides: Sides, runtime: FakeRuntime, caplog: pytest.LogCaptureFixture
):
    logging.getLogger("scorewitness").propagate = True
    caplog.set_level(logging.DEBUG)
    code, out = sides.join(Role.EVALUATOR)
    assert code == 0
    assert "waits for: approval of the model_owner, part of the model_owner" in out
    assert sides.join(Role.MODEL_OWNER)[0] == 0
    assert sides.wait()[0] == 0
    assert runtime.weights == [sides.files[Role.MODEL_OWNER].read_bytes()]

    receipt = sides.folder / "receipt.json"
    code, out = sides.run("check", str(receipt), "--allow-software")
    assert code == 0
    assert "10 of 20 right" in out
    assert "50.0% (95% interval 30% to 70%)" in out
    # Without the option, a run on plain software isn't good enough.
    assert sides.run("check", str(receipt))[0] == 1

    payload = b64decode(json.loads(receipt.read_text())["payload"]).decode()
    for place in (payload, caplog.text, str([r.__dict__ for r in caplog.records]), httpx.get(sides.run_url).text):
        assert SECRET not in place
        assert "GGUF" not in place
    left = [p for folder in ("in", "shm") for p in (sides.folder / folder).iterdir()]
    assert left == []


def test_the_terms_can_be_written_without_an_editor(sides: Sides):
    old = json.loads(sides.terms.read_text())
    names = ("title", "evaluator", "model_owner", "benchmark", "model", "workload")
    options = [x for name in names for x in (f"--{name.replace('_', '-')}", old[name])]
    code, out = sides.run("terms", *options, "--min-cases", "4", "--no-families")
    assert code == 0
    written = json.loads(out)
    assert {n: written[n] for n in names} == {n: old[n] for n in names}
    assert written["release"] == {"min_cases": 4, "min_family": 10, "families": False}
    assert "ANSWER: value" in terms_from_json(written).instruction
    assert sides.run("terms", *options, "--min-cases", "1")[0] == 2


def test_nothing_is_sent_to_an_enclave_that_fails_a_check(sides: Sides):
    code, out = sides.join(Role.EVALUATOR, "--terms", str(sides.terms))
    assert code == 1
    assert "FAILED  hardware" in out
    assert "Nothing was sent." in out
    sides.write_terms(workload="sha256:what-we-reviewed")
    assert "FAILED  workload" in sides.join(Role.EVALUATOR)[1]
    assert httpx.get(sides.run_url).status_code == 404


def test_a_side_cannot_send_another_file_than_it_promised(sides: Sides):
    sides.files[Role.MODEL_OWNER].write_bytes(b"another model")
    code, out = sides.join(Role.MODEL_OWNER)
    assert code == 2
    assert "another file" in out


def test_the_enclave_checks_the_promise_itself(sides: Sides, runtime: FakeRuntime):
    """Somebody with a changed client sends another model under the agreed terms."""
    sides.join(Role.EVALUATOR)
    agreed = terms_from_json(json.loads(sides.terms.read_text()))
    signer = Ed25519Signer(sides.keys[Role.MODEL_OWNER].read_text())
    signature = b64encode(signer.sign(agreed.approval).value).decode()
    body = {"terms": asdict(agreed), "role": "model_owner", "signature": signature}
    assert httpx.post(f"{sides.url}/v1/runs", json=body).status_code == 201
    key = httpx.get(f"{sides.url}/v1/evidence", params={"nonce": "n" * 32}).json()["sealing"]
    other = b"".join(seal(BytesIO(b"s" * 32 + b"other"), key, agreed.sealing_context(Role.MODEL_OWNER)))
    assert httpx.put(f"{sides.run_url}/parts/model_owner", content=other).status_code == 200
    assert "other model" in sides.wait()[1]
    assert runtime.weights == []


@pytest.mark.parametrize(
    ("error", "says"), [(SourceUnavailable(SECRET), "model failed"), (RuntimeError(SECRET), "enclave failed")]
)
def test_an_error_inside_never_quotes_what_was_private(
    sides: Sides, runtime: FakeRuntime, error: Exception, says: str, caplog: pytest.LogCaptureFixture
):
    runtime.fails_with = error
    sides.join(Role.EVALUATOR)
    sides.join(Role.MODEL_OWNER)
    code, out = sides.wait()
    assert (code, says in out) == (1, True)
    assert SECRET not in out + httpx.get(sides.run_url).text + str([r.__dict__ for r in caplog.records])


def test_the_enclave_refuses_strangers_and_steps_out_of_order(sides: Sides):
    agreed = json.loads(sides.terms.read_text())
    stranger = b64encode(Ed25519Signer(Ed25519Signer.new_key()).sign(b"x").value).decode()
    body = {"terms": agreed, "role": "evaluator", "signature": stranger}
    assert httpx.post(f"{sides.url}/v1/runs", json=body).status_code == 409
    assert httpx.post(f"{sides.url}/v1/runs", json=body | {"signature": "%"}).status_code == 422
    assert httpx.post(f"{sides.url}/v1/runs", json=body | {"terms": {}}).status_code == 422
    assert httpx.post(f"{sides.url}/v1/runs", json=body | {"terms": agreed | {"evaluator": "k"}}).status_code == 422
    sides.join(Role.EVALUATOR)
    early = httpx.put(f"{sides.run_url}/parts/model_owner", content=b"x")
    assert (early.status_code, "approve the terms first" in early.json()["detail"]) == (409, True)
    again = httpx.put(f"{sides.run_url}/parts/evaluator", content=b"x")
    assert (again.status_code, "already" in again.json()["detail"]) == (409, True)


async def test_the_same_terms_never_run_twice(tmp_path: Path, runtime: FakeRuntime):
    settings = EnclaveSettings(platform="software", incoming=tmp_path / "in", opened=tmp_path / "shm")
    runs = build_enclave(settings, runtime).runs
    id = ""
    for role, signer in ((Role.EVALUATOR, EVALUATOR), (Role.MODEL_OWNER, OWNER)):
        id = runs.propose(terms(), role, signer.sign(terms().approval).value)
        with pytest.raises(Refused):
            await runs.execute(id)
        runs.part_arrived(id, role)
    await runs.execute(id)
    with pytest.raises(Refused):
        await runs.execute(id)


def test_a_model_over_the_limit_is_stopped_while_it_arrives(sides: Sides):
    sides.files[Role.MODEL_OWNER].write_bytes(bytes(3 * 1024 * 1024))
    commitment = sides.run("prepare", "model_owner", str(sides.files[Role.MODEL_OWNER]))[1].strip()
    sides.write_terms(model=commitment)
    code, out = sides.join(Role.MODEL_OWNER)
    assert code == 2
    assert "larger than 1 MB" in out or "can't be reached" in out
    assert list((sides.folder / "in").iterdir()) == []


async def test_a_runtime_that_is_missing_or_stops_is_a_clean_error(tmp_path: Path):
    for program in (str(tmp_path / "nothing"), "false"):
        with pytest.raises(SourceUnavailable):
            async with LlamaServer(program, lambda _: FakeRuntime(), patience=2).running(tmp_path / "m"):
                pass


def test_an_enclave_never_starts_without_a_decision_about_its_platform(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SCOREWITNESS_ENCLAVE_PLATFORM", raising=False)
    with pytest.raises(ValueError, match="platform"):
        EnclaveSettings()  # type: ignore[call-arg]


def test_an_evidence_value_without_hardware_is_never_called_hardware():
    checks = appraise(Evidence("software", False, False, "w", "b"), binding="b", workload="w", allow_software=True)
    assert "without protected hardware" in checks[0].message


# --- for PySyft


def test_writes_the_claims_that_a_pysyft_enclave_accepts(tmp_path: Path):
    out = tmp_path / "receipt_claims.json"
    assert cli.main(["verify", "llama3-judges", "--syft-claims", str(out)]) == 0
    claims = json.loads(out.read_text())
    # The only keys that syft_enclaves.receipt.claims.read_job_claims lets a job set.
    assert set(claims) == {"subject", "evalPipeline", "evalDataset", "results"}
    metrics = {m["name"]: m["value"] for m in claims["results"]["metrics"]}
    assert metrics["accuracy"] == 0.65
    assert [m["id"] for m in claims["evalPipeline"]["models"]] == [
        "ollama/llama3.2-3b",
        "ollama/deepseek-r1-1.5b",
        "ollama/llama3-8b",
    ]
