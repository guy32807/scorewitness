# 4. A rank comes with the question whether it means anything

Status: accepted

## Context

With 100 questions, a gap of five points is often chance. A board that shows 71% above 68% without a word suggests more
than it knows.

## Decision

- Each score has a 95% Wilson interval. It behaves well near 0% and 100%, where the usual formula doesn't.
- Each recipe is compared with the first one by McNemar's exact test. Both answered the same questions, so only the
  questions where they differ count. This is more sensitive than comparing two intervals.
- Holm's method corrects for making several comparisons.
- The order stays by score. We add "could be tied with the first" and don't hide anything.

## Consequences

"Could be tied" doesn't mean "equally good". It means that this benchmark can't tell. The first place was also picked
because it had the best result, so its score is a little too good. The page says so where visitors try many recipes.

The formulas are 60 lines without a dependency. They're tested against published values and by properties.
