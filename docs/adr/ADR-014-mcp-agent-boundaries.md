# ADR-014: MCP Tool Surface and Authorisation

**Date:** 2026-12-09
**Milestone:** 4

## Context

M4 requires an independent MCP client to invoke EXISTS, CREATE, READ and DELETE without granting an agent infrastructure authority.

## Decision

Expose exactly these four record tools through a local stdio MCP server for the first demo; use the trusted launcher and an explicit configured table allowlist and operation scopes as the local authorisation boundary. Default to read/exists; grant create and delete separately to a dedicated disposable demo table. Do not expose table creation, arbitrary URL fetch, direct replica access or infrastructure commands. Configure the coordinator endpoint at launch, not through tool parameters. Validate table/key/value schemas and map HTTP errors to structured tool errors. Never interpret stored record values as instructions.

The local OS account and process launch are the authentication boundary, not an assertion that stdio provides remote authentication. If a remote transport is later introduced, require authenticated clients, transport security and per-client scopes before exposing it. The existing CRUD API and direct internal endpoints need network restrictions; MCP policy alone does not secure those paths.

## Alternatives Considered

Remote unauthenticated MCP (rejected); exposing the full REST API as tools (rejected: excessive authority); remote authenticated HTTP MCP (deferred until needed).

## Consequences

A local stdio client is sufficient to demonstrate MCP but does not provide multi-tenant isolation or independent remote identity. An authorised delete is destructive; use a dedicated test table. Prompt injection cannot be solved by schemas alone.

## Validation

Use an independent MCP client for list/call, run all four permitted tools, demonstrate denial for delete without scope and out-of-allowlist tables, and record actual results.
