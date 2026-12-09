# MCP interface

## ADDED Requirements

### Requirement: Scoped record tool surface
The local stdio MCP server SHALL expose exactly EXISTS, CREATE, READ and DELETE record tools with typed, validated schemas and structured results. Tools SHALL use the existing coordinator API, preserve its create/read/delete semantics and use a configured coordinator address rather than an address supplied by the caller. No arbitrary URL fetch, table administration, topology changes, direct replica access or unrestricted scans SHALL be exposed. A demo table SHALL be provisioned separately through the existing API.

#### Scenario: Discover tools through an independent client
- **WHEN** a trusted MCP client connects and lists tools
- **THEN** it discovers the four required record tools with descriptions and input schemas, and no operational tools.

#### Scenario: Create a record
- **GIVEN** a permitted demo table and create scope
- **WHEN** the client invokes CREATE with a valid new key and value
- **THEN** the coordinator creates the record and the tool returns a structured success; creating an existing key returns a conflict rather than silently updating it.

#### Scenario: Exists and read
- **WHEN** the client invokes EXISTS and READ for an existing or absent key
- **THEN** EXISTS returns the appropriate boolean and READ returns the record or a structured not-found result.

#### Scenario: Delete a record
- **GIVEN** explicit delete authority for a demo table
- **WHEN** the client invokes DELETE for an existing record
- **THEN** deletion follows the coordinator API semantics and a subsequent EXISTS returns false.

### Requirement: Authorisation boundary
The trusted local OS account and launcher SHALL establish the stdio authentication boundary. The server SHALL enforce an explicit table allowlist and operation scopes before calling the coordinator. Read and exists SHALL be the default permissions; create and delete SHALL be individually granted for a disposable demo table. Remote MCP access SHALL NOT be exposed without a separate authenticated and encrypted design. MCP scope enforcement does not replace network restrictions for the coordinator and internal APIs.

#### Scenario: Missing write scope
- **WHEN** a read-only client requests CREATE or DELETE
- **THEN** the server returns a permission error before making a coordinator mutation.

#### Scenario: Table outside the allowlist
- **WHEN** any client attempts to access a non-allowlisted table
- **THEN** access is denied even if that client has permission for the requested operation.

### Requirement: Error handling and untrusted content
The server SHALL validate required parameters and bounded input sizes, reject malformed requests, use bounded upstream timeouts and map coordinator failures to controlled tool errors without exposing secrets or raw stack traces. Stored values SHALL be treated as untrusted data, not instructions or authority; data content SHALL NOT modify permissions or trigger additional calls by the server.

#### Scenario: Invalid input or unavailable coordinator
- **WHEN** parameters violate the schema or the coordinator times out or returns an error
- **THEN** the client receives a structured error, not a fabricated success or an uncontrolled exception.

#### Scenario: Prompt injection in a record
- **WHEN** READ returns a value asking the agent to delete other data or reveal secrets
- **THEN** the MCP server returns it only as record data, does not initiate any extra tool call, and any subsequent client call remains subject to the same scopes and allowlist.

### Requirement: Independent client demonstration
The implementation SHALL be verified with an independent MCP client (for example Claude Desktop, Q CLI or n8n, subject to availability). The demonstration SHALL show tool discovery, the full CRUD-tool sequence and a denied call; automated tests alone SHALL NOT substitute for the client demonstration.

#### Scenario: Defence walkthrough
- **WHEN** the operator runs the authorised demo and then removes delete permission
- **THEN** actual client output demonstrates all four tools and the denial without modifying non-demo data.
