# Instructions for coding agents

- M1 is a private single-user pilot. Preserve the separation between MCP transport, intent schema, and catalog adapter.
- Never add raw chat ingestion, personal data logging, or persistent user profiles without explicit design review.
- Do not invent film availability. Keep mocks clearly isolated in tests; report missing credentials or upstream errors.
- Keep runtime containerized; do not require a separate LLM or OpenAI API key for the server.
- Run tests before committing. Do not commit .env or credentials. Do not publish the repository publicly.
- Keep ranking deterministic. Persist only explicit film criteria, results and feedback. Keep automated evaluation and frontend out of the pilot.
