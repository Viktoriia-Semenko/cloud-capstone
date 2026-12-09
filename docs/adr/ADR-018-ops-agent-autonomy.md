# ADR-018: Ops Agent Autonomy and Safety

**Date:** 2026-12-09
**Milestone:** 5

## Context

M5 requires an agent that uses alerts and metrics to propose operational actions and reasons. M4 MCP is a separate record tool interface.

## Decision

Implement a read-only adviser over Prometheus/Alertmanager and topology summaries. Prefer a model-backed agent (verify Bedrock permissions in Academy or use a local model); supply only operational facts, not stored user payloads or secrets. Produce a structured action from {rebalance, scale_up, scale_down, no_action}, evidence, rationale and preconditions. Validate output against capacity bounds, health and migration state. If model access is unavailable, demonstrate deterministic fallback separately and document the limitation; do not label it a verified model integration.

The agent cannot change topology, invoke Docker, edit scaling thresholds or delete records. The deterministic scaling controller follows ADR-016 independently. Any optional agent-initiated execution requires a separate human approval gate bound to a specific proposal and current topology generation, with revalidation and an audit trail.

## Alternatives Considered

Unrestricted autonomous agent (rejected: destructive errors and prompt injection); fixed rules only (useful fallback, not the preferred model-backed demonstration); human-only diagnosis (does not meet required agent task).

## Consequences

Human approval adds delay but bounds risk. Model advice can be wrong or unavailable; controller guards remain authoritative. Academy model availability is not yet verified.

## Validation

Feed real alerts and healthy/overloaded/lagging examples, inspect structured proposals and evidence, verify invalid output is rejected and no mutation authority is present.
