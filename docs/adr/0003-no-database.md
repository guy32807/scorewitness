# 3. No database: files in Git, and receipts that stand alone

Status: accepted

## Context

The hosted copy has to be free, and serverless functions keep no files. The data is small and only grows when somebody
records new answers.

## Decision

Benchmarks, recorded answers and claims are files in the repository. A receipt holds everything needed to check it, and
the server doesn't store it.

## Consequences

- The history of every claim is public and can't be changed quietly.
- Any copy can do the same work, so there is nothing to back up and nothing to migrate.
- Visitors can score and witness recipes, but they can't publish a claim on the board. That takes a pull request.
- When claims come in from many people at once, this no longer fits. Then `Ledger` gets a second adapter with a database,
  and the core stays as it is.
