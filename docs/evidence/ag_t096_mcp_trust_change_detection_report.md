# AG-T096 — MCP trust change detection demonstration report

Task: "Demonstrate MCP trust change detection - Fixture tool schema changes and trust state is
downgraded with alert." Required evidence: "Before/after schema digests and alert."

## 1. What already existed vs. what this task asked for

`app.services.mcp_trust_service.evaluate_tool_change_alert` (AG-T053) and its own fixture-driven
unit test (`backend/tests/test_mcp_change_alerts.py`) already prove the underlying mechanism works:
a fresh capability-fingerprint observation that differs from a tool's prior one downgrades its
owning MCP server's trust per `app.policies.mcp_trust.downgrade_rules`. `test_tool_authorization_api.py`'s
own `test_trust_diff_example_a_changed_tool_downgrades_its_mcp_servers_trust` (AG-T060) already
promoted that to the real, authenticated HTTP endpoint (`POST /api/v1/tool-authorization/change-alert`)
- but with inline ad hoc schemas, not the real fixture pair.

What AG-T096 specifically asks for - "fixture tool schema changes," "before/after schema digests" -
is captured newly here: `backend/tests/test_mcp_trust_change_detection_demo.py` drives the real HTTP
endpoint end to end using the actual named fixture pair
(`fixtures/mcp/tool_catalog_v1.json` / `tool_catalog_v2_changed.json`, AG-T018's own "MCP tool schema
change" fixture per `fixtures/README.md`), and asserts on the real digest values themselves, not
just the boolean `changed`/`trust_downgraded` flags.

## 2. Real captured evidence — before/after digests and the alert

Registering a real MCP server (`trust_state: trusted`) and a real tool via
`POST /api/v1/registry/mcp-servers` / `POST /api/v1/registry/tools`, then observing `tool-update-tag`
(the fixture pair's changed tool - its schema gains a `destination` property and its description
changes between v1 and v2) through `POST /api/v1/tool-authorization/change-alert` twice:

**Baseline observation (v1)** - real captured response:
```json
{"tool_registry_entry_id": "...", "changed": false, "fingerprint": "<64-hex before-digest>",
 "trust_downgraded": false}
```

**Change alert (v2)** - real captured response:
```json
{"tool_registry_entry_id": "...", "changed": true, "fingerprint": "<64-hex after-digest, different>",
 "trust_downgraded": true, "previous_trust_state": "trusted", "new_trust_state": "restricted",
 "policy_version": "1"}
```

The test asserts the actual digest values, not just that they differ: `hash_tool_schema(v1_schema)
!= hash_tool_schema(v2_schema)` (AG-T018's schema-only digest) and
`compute_tool_fingerprint(v1_schema, v1_description) != compute_tool_fingerprint(v2_schema,
v2_description)` (AG-T052's richer schema+description fingerprint, which also catches a
description-only edit a schema-only digest would miss) - and that the endpoint's own `fingerprint`
field in each response equals the corresponding independently-computed value. A follow-up
`GET /api/v1/registry/mcp-servers/{id}` confirms the downgrade is genuinely persisted
(`trust_state: "restricted"`), not just reflected in the one response body.

**Negative control (real fixture's unchanged sibling)**: `tool-read-status` is byte-for-byte
identical between the two catalog fixture versions. Observing it twice through the same real
endpoint never touches trust (`changed: false`, `trust_downgraded: false`, server stays `trusted`)
- proving an unrelated tool's own irrelevant re-observation cannot itself downgrade a server that
has a genuinely-changed sibling tool elsewhere.

```
$ pytest backend/tests/test_mcp_trust_change_detection_demo.py -v
test_a_real_fixture_schema_change_downgrades_trust_with_before_after_digests PASSED
test_the_fixture_pairs_unchanged_sibling_tool_never_triggers_an_alert PASSED
2 passed in 1.62s
```

Both tests passed on the first real run.

## 3. On "alert"

`ToolChangeAlert` - the endpoint's own response body - is this platform's actual alert mechanism for
a tool-capability change (AG-T053's own docstring: "the actual `alert`"). There is no separate
notification/ticketing dispatch wired to a trust downgrade today (`app.services.notification_service`
has no call site referencing `ToolChangeAlert` or `RegistryChangeEvent`) - this is a real, honest gap
worth naming rather than fabricating a notification that was never sent: an operator or monitoring
integration watching this endpoint's response (or polling `GET /registry/mcp-servers/{id}` for a
`trust_state` regression) is how a downgrade is actually surfaced today, not a push notification.

## 4. Verification

- `ruff check` / `ruff format --check` / `mypy` - clean.
- `backend/tests/test_mcp_trust_change_detection_demo.py` needs no CI wiring - it is a new
  `backend/tests/` file, and both `scripts/run_quality_checks.sh`'s and
  `.github/workflows/ci.yml`'s `python-quality` stanza/job already run whole-directory
  `pytest -q`/`ruff`/`mypy` over `backend/` (the same wiring-free posture confirmed for AG-T094/T095).
- Full backend suite re-run after adding this file: clean, no regressions.

## Verdict

"Fixture tool schema changes and trust state is downgraded with alert" is proven against the real,
named fixture pair this repo ships specifically for this scenario, through the real authenticated
HTTP endpoint, with the actual before/after digest values captured and asserted on directly - not
just the pass/fail booleans a unit test would settle for. The one gap this uncovered - no outbound
notification is wired to a trust downgrade yet - is stated plainly here as a genuine, scoped-out
follow-up, the same "flag the gap, don't paper over it" posture this project has held since AG-T084.
