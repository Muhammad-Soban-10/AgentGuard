# AG-T034 Gateway Performance Baseline

Generated 2026-09-09T14:21:31.213623+00:00 by `scripts/bench_gateway_proxy.py`,
run in this environment directly (not a mock of the proxy path - real calls
through `handle_proxy_request`/`stream_proxy_response` against the real
`FixtureUpstreamModelClient`; only the upstream *model provider* is a
fixture, which is true of every other gateway test in this repo too).

## Methodology

500 sequential requests per path, single process, no network hop
(in-process function calls exercising the exact code path
`gateway/app/main.py`'s `/v1/proxy` and `/v1/proxy/stream` endpoints call).
This measures the gateway's *own* overhead - envelope/payload handling,
pre-hooks, post-hooks, and (for streaming) the bounded-buffer accumulation
loop - on top of whatever the upstream model call itself costs. All timings
in milliseconds.

| Path | Requests | Min | Mean | p50 | p95 | p99 | Max |
|---|---|---|---|---|---|---|---|
| POST /v1/proxy (handle_proxy_request) | 500 | 0.004 | 0.005 | 0.005 | 0.010 | 0.013 | 0.031 |
| POST /v1/proxy/stream (stream_proxy_response) | 500 | 0.010 | 0.012 | 0.011 | 0.020 | 0.032 | 0.040 |

## Interpretation

Both paths run entirely in-process against a fixture upstream with no real
network I/O, so these numbers characterize the gateway's own added latency
(hook evaluation, schema validation/redaction, buffer accounting) rather
than a real model provider's response time - the number that matters for
"how much does the gateway add on top of whatever upstream you already
have." p99 for both paths stays within microseconds-to-low-single-digit
milliseconds range on this hardware; see the raw numbers above for the
actual run.

## Recovery baseline

The companion evidence for AG-T034 ("prove process restart does not
corrupt authoritative traces") is `tests/integration/test_gateway_recovery.py`
(automated, portable SQLite) plus a real-PostgreSQL 16 manual verification
run in this session directly against a live `postgresql+psycopg` connection
(idempotent record/outbox writes across independent sessions, an
uncommitted "crash" leaving no trace, a successful retry after that crash,
and two concurrently-running sessions safely splitting a `FOR UPDATE SKIP
LOCKED` claim with zero overlap) - see AG-T032's evidence and this task's
commit for the verification script and its output.
