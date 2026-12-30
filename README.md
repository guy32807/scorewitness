# Scorewitness

**A witness for benchmark scores.** Give it a claim such as "this combination of models gets 78% on these questions". It
runs the claim again, says where it breaks, and signs a receipt that anyone can check.

It can also score a **private model on private questions**, in an enclave where neither side sees the other's part.

[Live demo](https://scorewitness.vercel.app) · [Double-blind demo](https://scorewitness.vercel.app/#/double-blind) · [API description](docs/openapi.json) · [Receipt format](docs/receipt.md) ·
[Decisions](docs/adr) · [Runbook](docs/runbook.md)

## Why

Leaderboards for combined models ("fusions") have three questions behind each number:

1. **Is it true?** Somebody else has to get the same score.
2. **If not, where does it break?** "Not reproduced" helps nobody. "These nine questions come out differently" does.
3. **Does the gap mean anything?** With 100 questions, five points are often chance.

Scorewitness answers all three. A recipe is one line of [url4](https://pypi.org/project/url4/), so a whole run fits into
a message:

```
(a:/ollama/llama3.2-3b($input)!'Solve this …', b:/ollama/llama3-8b($input)!'Solve this …')!/scorewitness/agree?needed=2
```

## Try it

No model, no key and no account are needed, because the answers of the models are recorded in this repository:

```sh
uvx --from git+https://github.com/guy32807/scorewitness scorewitness board
uvx --from git+https://github.com/guy32807/scorewitness scorewitness verify broken-better-results
```

The second claim is one of six that are broken on purpose. The exit code is 0 for confirmed, 1 for contradicted and 3 for
"can't be checked", so a CI job can use it.

## What came out

![The board: score against compute, with intervals](docs/board.png)

| Recipe | Score | 95% interval | Compute |
| --- | --- | --- | --- |
| DeepSeek R1 1.5B alone | 77% | 68% to 84% | 0.89 |
| Stop when two of three agree | 72% | 63% to 80% | 2.80 |
| Vote of three | 72% | 63% to 80% | 4.01 |
| Llama 3 8B judges two drafts | 65% | 55% to 74% | 7.39 |
| Llama 3.2 3B alone | 64% | 54% to 73% | 1.00 |
| Llama 3 8B alone | 63% | 53% to 72% | 2.11 |
| Llama 3.2 3B judges two drafts | 53% | 43% to 62% | 4.18 |
| Gemma 7B alone | 45% | 36% to 55% | 1.76 |

- No combination beat the best single model here, which is also the smallest and the cheapest one.
- Stopping when two agree gave exactly the score of the full vote, for 30% less compute.
- The first six could still be tied. This benchmark can only tell the last two from the first.

## Double-blind runs

A public benchmark can be learned by heart. Private questions fix that, but then one side has to hand over its secret.
Here, neither does:

```mermaid
sequenceDiagram
  participant E as Evaluator (questions)
  participant X as Enclave
  participant M as Model owner (weights)
  E->>M: Terms: two salted commitments, digest of the code, what may come out
  E->>X: Which code runs? (fresh nonce)
  X-->>E: Evidence, signed by the platform, with the enclave's keys in it
  E->>X: Approval and encrypted questions
  M->>X: The same checks, then approval and encrypted weights
  Note over X: runs once, deletes both
  X-->>E: Agreed result and receipt
  X-->>M: Agreed result and receipt
```

The receipt carries the platform's evidence, so it can be checked without trusting a published key. On the
[demo page](https://scorewitness.vercel.app/#/double-blind) you can try to forge one.

Practice on your own computer, with Docker and any small GGUF model:

```sh
docker compose -f deploy/compose.yaml up --build --detach --wait
uv run python scripts/practice_run.py model.gguf http://127.0.0.1:8080 receipt.json
```

**What has been tried:** the whole run in the container, with a real model (Qwen 2.5 0.5B, 60 new questions, 22 minutes
on two CPU cores, 20% right), without protected hardware. The Kubernetes files, on a local cluster. **What hasn't:**
a run on a real Confidential Space machine. The Terraform files are validated only, and Google's evidence is tested with
tokens in the documented form, signed by a test key.

[Design, threats and limits](docs/adr/0006-double-blind.md) · [Run an enclave](docs/deploy-enclave.md) ·
[Receipt](docs/sealed-receipt.md) · [Results for a PySyft enclave](docs/sealed-receipt.md#with-pysyft)

## How it works

```mermaid
flowchart LR
  subgraph entrypoints
    http[HTTP API]
    cli[Command line]
  end
  subgraph application
    witness[Witness] --> evaluate[Run a recipe]
    board[Board]
    receipt[Receipt]
  end
  subgraph domain
    rules[Recipe, claim, statistics]
  end
  subgraph adapters
    url4[url4 lines]
    tape[Recorded answers]
    models[Model server]
    key[Ed25519]
    files[Files in Git]
  end
  entrypoints --> application --> domain
  adapters -- fit the ports of --> application
```

The core has no I/O and imports no framework. [Clean architecture's dependency rule](docs/adr/0001-hexagonal-core.md) is
checked by `import-linter` in CI, so it isn't only a drawing. In terms of SOLID:

| Principle | Where to look |
| --- | --- |
| Single responsibility | `domain/recipe.py` decides what is needed next, `application/evaluate.py` gets it, `domain/claim.py` judges |
| Open/closed | a new way to combine answers is a class and one line in the `REDUCERS` registry |
| Liskov substitution | `Tape`, `Recorder` and `OpenAICompatible` are used in the same place, and raise the same three errors |
| Interface segregation | the ports in `application/ports.py` have one or two methods each |
| Dependency inversion | the core owns the ports, and only `bootstrap.py` knows the adapters |

Some details that may be worth a look:

- **Recipes run on demand.** A step runs when something needs its answer, once, and side by side with others where
  possible. So "stop when two agree" really saves the third call. A test shows for all 64 combinations of answers that it
  never changes what a vote of three says.
- **Everything is named by its content.** Questions, answers and claims have SHA-256 fingerprints, so an edited answer or
  another version of the questions is noticed.
- **Receipts use open standards**, [in-toto and DSSE](docs/receipt.md). Python signs, and the browser checks.
- **Exact statistics.** Wilson intervals, McNemar's exact test and Holm's correction, in 60 lines without a dependency.

## What it doesn't prove

- A replay shows that the score follows from the recorded answers. Somebody who invents answers and records them properly
  passes. Only asking the models again can notice that: `scorewitness verify … --fresh`.
- "Could be tied" means that this benchmark can't tell the difference. It doesn't mean that there is none.
- The benchmark is small and generated from templates, and the models are small and old. The numbers say something about
  this setup, and nothing about language models in general.
- Compute (tokens × billions of parameters) stands in for a price, because these models run at home.
- The benchmark behind the board is public, so a model could have learned it. A double-blind run avoids that, and has
  [limits of its own](docs/adr/0006-double-blind.md#what-it-doesnt-protect-against).

## Work on it

```sh
uv sync
uv run pytest --cov=scorewitness
cd web && npm ci && npm test && npm run build
```

[AGENTS.md](AGENTS.md) has the rules and all checks, and the [runbook](docs/runbook.md) has everything about running it.

## Thanks

The idea that a score counts only once someone else reproduces it, and that a run fits into one line, comes from
[ScreamingFace](https://github.com/ScreamingFace/screamingface) and its url4 library. Scorewitness can read the fusion
lines that the ScreamingFace client writes, but its recordings can't be exchanged with that project's. This is an
independent practice project, and neither ScreamingFace nor OpenMined is involved in it.

Licensed under [Apache 2.0](LICENSE). One test file, `tests/data/screamingface-pair.url4`, comes from ScreamingFace
under the same license.
