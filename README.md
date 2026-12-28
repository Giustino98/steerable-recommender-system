# Steerable Recommender System

M1 is a private single-user movie recommender. ChatGPT supplies conversational context and assesses candidates. Python validates the set, ranks it and stores explicit history in PostgreSQL. There is no separate model API key.

## Run locally

Use Docker Desktop with Compose and Make. Put a TMDB API Read Access Token in the ignored .env file as TMDB_READ_TOKEN. Leave it empty for connectivity tests. Never paste the token into chat.

```sh
make up
make smoke
make check
```

Connect MCP Inspector over Streamable HTTP at http://127.0.0.1:8787/mcp. The containers restart with Docker unless stopped explicitly. Use make logs for diagnostics and make down to stop without dropping the volume. The Mac must be awake. Test and type checking use a separate Compose project. Run make test or make typecheck individually. The integration test clears only its disposable test history when run via Make.

## Try it manually

1. Call srs_ping and verify catalog_configured. Call movie_history. Resolve provider IDs with list_streaming_providers for IT.
2. Call start_recommendation with the provider IDs, country IT, prefer ["psychological tension"], avoid ["gore"], remembered ["classic direction"] and max_runtime 110.
3. Call finish_recommendation with the run_id and an assessment for each real candidate. Use fields tmdb_id, fit, novelty, violates_avoid and evidence. Remove one ID to check recovery, then resubmit the complete list.
4. Save an explicit seen reaction with record_movie_feedback on a returned ID. Repeat the search. Check movie_history after a restart. The film should be excluded and the remembered descriptor absent.

After connecting ChatGPT, try “Consigliami un thriller in Italia su Netflix, senza gore, massimo 110 minuti”, “Più insolito, stesso limite”, “Il primo l’ho già visto, dammene un altro”. In a new chat ask what was suggested and what you explicitly marked as seen.

## Boundaries

- srs/server.py adapts MCP and maps expected domain problems to status, code and action. Unexpected exceptions remain MCP errors with masked client details. Missing TMDB credentials fail only live calls.
- srs/application coordinates searches. Pending runs expire after 30 minutes or restart. Run one process. A run ID is not a user identity.
- srs/domain rejects duplicate or missing scores, removes excluded and weak matches, blends fit and novelty by discovery and breaks ties by fit then ID. Scores are model judgments. The first TMDB discovery page limits recall.
- srs/infrastructure verifies flatrate availability via TMDB and stores completed requests, suggested IDs and titles, and the latest explicit reaction per title. All reactions suppress that title. No transcripts, inferred hints or model evidence are stored. History shows five searches. Data stays in the volume until deleted.
- [Skill](plugin/skills/recommend-movies/SKILL.md) describes the conversational workflow. Server instructions provide a shorter fallback. Pushing code does not install a Skill in ChatGPT.

## Remote use

This build shares one database across callers and has no authentication. Keep it on loopback. Do not point a public tunnel at this version. Before remote use add authenticated access restricted to the owner, use a managed PostgreSQL URL with TLS, configure TMDB_READ_TOKEN and register a stable HTTPS /mcp URL with the Skill in ChatGPT. Never deploy the local Compose credentials. The earlier synthetic M0 tunnel is unrelated.

This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability data provided by JustWatch via TMDB.
