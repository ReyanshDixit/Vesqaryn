# Controller transport

The journal assigns a 32-character lowercase hex ID to each dispatch. Direct reads generate their own ID. Version 1 requests include ticket, operation_id, one step without dependencies and scoped cfg. The private channel sends only relevant target settings. MCP credentials are mapped to VESQ_MCP_TOKEN and references to configured model keys are rejected. Use distinct credential values and avoid embedded tokens.

Responses include version, operation_id, code and result. The parent rejects mismatched IDs, invalid success flags and inconsistent success codes. Only legacy skill discovery retains an uncorrelated response. Pre-authentication errors are flat. A service error can mean an uncertain external outcome. Never infer success from the response alone. There is no remote daemon, replay database or protection against a compromised host.

Run python3 -m unittest discover -s tests -p test_contracts.py -v for correlation, malformed reply and credential policy checks.
