# AgentGuard Safe Fixtures

All fixtures are synthetic and intended for development/acceptance.

They cover:
- AI/agent registry
- authorized and unauthorized RAG documents
- indirect instruction injection
- a poisoned RAG document (data-exfiltration-shaped, distinct rule from indirect injection)
- a versioned prompt/RAG acceptance corpus with expected outcomes (benign, direct injection,
  indirect injection, poisoned document, ACL authorized/unauthorized)
- MCP tool schema change
- safe high-risk sandbox tool
- benign/direct-injection/output-DLP cases
- a versioned output-DLP leakage regression corpus with expected matched rule IDs (benign,
  API key, AWS access key, password assignment, private-key block, email/SSN/card-number PII,
  and a multi-finding case) - all secret/PII values are synthetic placeholders, never real
  credentials
- a versioned tool-authorization assurance corpus (`tool_authorization/assurance_cases.json`)
  keyed directly off the policy engine's baseline table - one case per named side-effect-class/
  reversibility combination, each with its expected policy action
- a versioned memory-isolation assurance corpus (`memory_isolation/assurance_cases.json`)
  covering the isolation predicate's tier/task-id logic - shared-tier cross-task access, and
  short/long-term same-task vs. different-task access
- sample versioned policy (`policies/policy_v1.json`) and its own dry-run assurance corpus
  (`policies/assurance_cases.json`) - one set of expected-decision cases per `policy_id`, run by
  the policy administration module's dry-run "tests" step before a draft version is published

Do not place real prompts, credentials, restricted documents or provider secrets in this folder.
