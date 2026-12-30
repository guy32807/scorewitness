# Runbook

## Run it

    uv sync
    (cd web && npm ci && npm run build)
    SCOREWITNESS_WEB=public uv run uvicorn scorewitness.entrypoints.http.server:app --port 8700

For work on the page, run `npm run dev` in `web/` as well, and open port 5700.

| Setting | Meaning |
| --- | --- |
| `SCOREWITNESS_SIGNING_KEY` | private Ed25519 key as base64, from `scorewitness new-key`. Without it, receipts are unsigned |
| `SCOREWITNESS_WEB` | folder with the built page, when the app should serve it |
| `SCOREWITNESS_DATA` | another folder with benchmarks, tapes and ledger |

For the enclave of a double-blind run, see [its own guide](deploy-enclave.md).

## Deploy it

    (cd web && npm ci && npm run build)
    npx vercel deploy --prod

Always build first. Vercel looks for `public/` in the upload, before it builds the page itself.

## Is it well?

- `/healthz`: the process runs.
- `/readyz`: the data is there, with the number of answers and claims. It also says whether receipts are signed. A
  missing key is no outage, so the status stays 200.

Each request writes one JSON line with `trace`, `path`, `status` and `ms`. Every error message has the same `trace`.

## When something is wrong

| What you see | Likely reason | What to do |
| --- | --- | --- |
| `/readyz` says 503 | the data isn't in the build | check that `src/scorewitness/data` is part of the package |
| `receipts: unsigned` | the key isn't set for this environment | set it, and deploy again |
| The build on Vercel fails with `ENOENT … public/assets`, or the page is 404 while the API works | `public/` was old or missing in the upload | build the page first, then deploy, as above |
| The app doesn't start, "A key is 32 bytes" | the key was cut or has a line break | set the key again. The message never contains it |
| An honest claim is contradicted | a rule for grading or cost has changed | that's a real change of meaning. Run `scripts/make_ledger.py`, and explain it in the pull request |
| "The signature doesn't fit" for an old receipt | the key was replaced | see below |

## Replace the key

1. `scorewitness new-key`, and set the private half as a secret.
2. Deploy, and check `/.well-known/scorewitness-keys.json`.

Receipts signed with the old key no longer check against the published one. If that ever matters, publish the old public
key next to the new one: the format is a list, and each receipt names its key.

If the private key leaks, replace it at once. Anyone who has it can sign false receipts, so say publicly from which time
on the old key can't be trusted.

## Record new answers

With [Ollama](https://ollama.com) and the models from `src/scorewitness/data/models.json`:

    uv run python scripts/make_recipes.py
    uv run python scripts/record.py
    uv run python scripts/make_ledger.py

Answers that are on the tape already aren't asked again, so an interrupted run can go on.
