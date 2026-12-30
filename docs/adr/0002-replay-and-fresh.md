# 2. Two methods, and a receipt that names which one was used

Status: accepted

## Context

"Reproduced" can mean two things. Models don't give the same answer twice in every setup, even at temperature 0. So an
exact match is too much to ask of a new run, and a close match is too little to ask of a replay.

## Decision

- **Replay** uses recorded answers and must match exactly: each result, the cost and the evidence. It proves that the
  score follows from the answers. It's free and takes milliseconds.
- **Fresh** asks the models again. It compares both runs with McNemar's exact test, and contradicts the claim only when
  the gap is more than chance.

A receipt always names its method. There are three verdicts, because "we couldn't check this" must never look like "this
is wrong", or like "this is right".

## Consequences

A replay can't notice somebody who invents answers and records them properly. Only a fresh run can. We say this on the
page and in the README.

A fresh run that finds no difference is weak evidence when the benchmark is small. That's why the receipt holds both
scores and the interval, and not only the verdict.
