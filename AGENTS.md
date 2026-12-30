# Instructions for coding agents

- M4 is an invitation-only multi-user beta. Scope every history operation to the verified viewer. Preserve the separation between MCP transport, intent schema, and catalog adapter.
- Never add raw chat ingestion, personal data logging, or persistent user profiles without explicit design review.
- Do not invent film availability. Keep mocks clearly isolated in tests; report missing credentials or upstream errors.
- Keep runtime containerized; do not require a separate LLM or OpenAI API key for the server.
- Run tests before committing. Do not commit .env or credentials. Do not publish the repository publicly.
- Keep ranking deterministic. Persist only explicit film criteria, results and feedback. Keep automatic evaluation out of the pilot. Limit the UI to the MCP results widget. Keep telemetry opt-in and free of user text.
