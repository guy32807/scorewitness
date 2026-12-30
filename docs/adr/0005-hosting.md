# 5. One function and static files on Vercel

Status: accepted

## Context

The demo should be free, always reachable, and need no care.

## Decision

The FastAPI app runs as one Python function. The web page is built into `public/`, which is served from the edge network.
Both share one address, so there is no CORS and the Content Security Policy can be strict.

The hosted copy only replays. It never calls a model, so it has no costs that a visitor could run up, and the work for a
request has a fixed upper limit: at most 12 steps for each of 100 questions, all from memory.

## Consequences

- The first request after a pause is slower, because the function has to start.
- There is no rate limit in the app. A counter in memory would mean little with several instances. The platform protects
  against floods, and the size limits keep each request cheap.
- Nothing in the code depends on Vercel. `uvicorn` runs the same app, see the runbook.
