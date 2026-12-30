# 1. A core without I/O, with ports and adapters around it

Status: accepted

## Context

The value of this project is a judgement: does this score follow from this evidence? That judgement must be easy to
test, and it has to stay the same whether the answers come from a file or from a model, and whether the question comes
over HTTP or from a terminal.

## Decision

We follow the dependency rule of clean architecture, in its hexagonal form.

- `domain` holds plain values and rules. It has no I/O, no `async` and no framework.
- `application` holds the use cases, and the ports that they need. A port is a `Protocol`, and it's as small as its user.
- `adapters` fit the ports to url4, files, Ed25519 and model servers. No adapter knows another one.
- `bootstrap.py` is the only place that picks adapters.
- `entrypoints` are HTTP and the command line. They translate, and they decide nothing.

`import-linter` checks these rules in CI, so they can't be broken by accident.

The way in which answers are combined is a small state machine (`Reducer.decide`). It says which steps it needs next, or
that it's done. So the rule "stop when two agree" is tested with a dictionary, and only one place in the code runs calls
side by side.

## What we left out on purpose

- No use case classes with one method, no mappers between identical types, no dependency injection framework.
- No repository for writing, because nothing is written.
- No event bus. There is one process and one reader of each result.

Each of these solves a problem that we don't have. They would make the code longer and no safer.

## Consequences

A new way to combine answers is a new class in `domain/recipe.py` and one line in the registry of the url4 adapter. A new
source of answers is one class with one method. The price is one more file to open when you follow a request from the
route to the rule.
