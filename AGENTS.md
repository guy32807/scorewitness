# For coding agents (and people)

Read `docs/adr/0001-hexagonal-core.md` first. The rules that matter:

- `domain` and `application` import no framework, no network and no files. `uv run lint-imports` checks it.
- New ways to combine answers: a class in `domain/recipe.py`, and one entry in `REDUCERS` in `adapters/url4_recipes.py`.
- Never guess. An answer without a mark is wrong, a recipe that isn't fully understood is refused, and a claim that can't
  be checked gets its own verdict.
- Don't edit `src/scorewitness/data/tapes/main` by hand. Record answers with `scripts/record.py`.
- `tapes/altered` and the claims named `broken-*` are wrong on purpose. Don't repair them.
- The enclave (`http/enclave.py`, `sealed_*.py`) never puts text from a part, a model or an exception into a log, an
  error or a reply. Failures have fixed names in `Problem`. Read `docs/adr/0006-double-blind.md` before you change it.
- A new safety rule needs a test that tries to break it, in `tests/test_sealed.py`.
- After a change to the HTTP API: `uv run scorewitness openapi > docs/openapi.json`, then `npm run types` in `web/`.

Before you finish, all of these must pass:

    uv run ruff check && uv run ruff format --check
    uv run pyright
    uv run lint-imports
    uv run pytest --cov=scorewitness
    (cd web && npm test && npm run build)
