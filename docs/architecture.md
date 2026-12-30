# Developer guide

[Quick start](../README.md) · [Deployment](deployment.md) · [ChatGPT skill](../plugin/skills/recommend-movies/SKILL.md)

## Code map

[`server.py`](../src/srs/server.py) is the composition root. It configures authentication and tracing, initializes PostgreSQL and wires the adapters into the application service.

| Package | Responsibility |
| --- | --- |
| [Presentation](../src/srs/presentation) | MCP tools, elicitation, widget resources, tool tracing and error responses |
| [Application](../src/srs/application) | Orchestrate the search, assessment, selection and feedback workflows |
| [Domain](../src/srs/domain) | Session identity, immutable value objects, constraints, taste profile and ranking rules |
| [Adapters](../src/srs/adapters) | Translate TMDB payloads and PostgreSQL rows into movie and session data |
| [Infrastructure](../src/srs/infrastructure) | HTTP transport, database connections and schema, Google OAuth and OpenTelemetry |

The application consumes the [catalog and history contracts](../src/srs/application/ports.py). Tests can substitute either adapter. Domain code runs without a network or database connection.

## Lifetime and identity

The synchronous composition root owns the PostgreSQL pool, HTTP client, six catalog workers and optional tracer. It closes them in reverse order when the server exits. The shared TMDB adapter has a process-wide budget of 20 request starts per second. A 429 can trigger one retry after a short delay. Longer or unsupported retry hints fail without an immediate retry.

Each personalized call resolves the Google subject from the authenticated request. A new application service receives a history adapter bound to the internal viewer ID. The tool schema has no account selector. PostgreSQL scopes all five data tables by viewer and the application explicitly filters every query. Composite keys enforce film and run ownership. This is application-level isolation. Database administrators can access all rows.

## Run locally

Use Docker Desktop with Compose and Make. Put a TMDB API Read Access Token in the ignored .env file as TMDB_READ_TOKEN. Leave it empty for connectivity tests. Never paste the token into chat.

```sh
make up
make smoke
make check
```

Connect MCP Inspector over Streamable HTTP at http://127.0.0.1:8787/mcp. The containers restart with Docker unless stopped explicitly. Use make logs for diagnostics and make down to stop without dropping the volume. The Mac must be awake. Test and type checking use a separate Compose project. Run make test or make typecheck individually. The integration test clears only its disposable test history when run via Make.

## Try it manually

1. Verify srs_ping and call movie_history. Confirm country and save subscriptions via configure_streaming, or provide country and provider_ids for one request.
2. Call start_recommendation with prefer, avoid, optional filters and a plan. Example with saved platforms:

```json
{"prefer":["psychological tension"],"avoid":["gore"],"max_runtime":110,"plan":{"strategies":[{"keyword":"alienation"},{"keyword":"obsession"},{"similar_to":"Vertigo","similar_year":1958}]}}
```

3. If fewer than ten strong matches remain and can_expand is true, call expand_recommendation once with complementary strategies. It keeps existing candidates and hard constraints, adds up to 24 candidates and rotates the run_id. Call finish_recommendation with run_id and assessments for the best 12–16 candidates (all if fewer than 12). Use tmdb_id, fit, novelty, violates_avoid and evidence. Only final results have confirmed individual offers.
4. Call more_recommendations with the completed run_id to rerank remaining candidates. For a new plan pass previous_run_id to start_recommendation. For explicit changes to hard constraints set replace_constraints=true and send the complete new set.
5. Call record_movie_feedback for a recommended ID with reaction liked and optional aspects such as `{"appreciated":["liminal spaces"],"disliked":[]}`. For an explicitly reviewed film outside previous selections, record_title_feedback requires an exact title and year. The additive feedback.external_movie column stores catalog ID, title and genres for these films without creating a search. Check movie_history in a new session.

After connecting ChatGPT, try “Consigliami un thriller in Italia su Netflix, senza gore, massimo 110 minuti”, “Più insolito, stesso limite”, “Il primo l’ho già visto, dammene un altro”. In a new chat ask what was suggested and what you explicitly marked as seen.

## Selection widget

Use streaming_picker after confirming country to choose between saved and one-time subscriptions. Native form clients can still use configure_streaming. Pass 3–5 short cinematic directions in finish_recommendation. The widget lets users edit multiple choices locally before requesting a new search.

Swipe or drag horizontally, use the progress segments or press Left and Right on the focused card. Click or tap the right half to advance and the left half to go back. The five actions stay visible. Dettagli and Simili continue in chat. Each completed run includes up to three headline suggestions in movies and the remaining verified cards in additional_movies. Aim for ten or more films. Narrow searches, exclusions, low relevance and missing offers can reduce the count. The initial assessment and offer checks may take longer. Browsing does not call MCP or change run_id. Posters load independently.

On open, selection_state restores the pending choice and previously watched films. Già visto gives two seconds after the last edit to undo, then sends a batch automatically. Closing before confirmation can lose pending edits. You can browse and mark other films during a write. Unconfirmed items remain selected for retry. At the end, Chiedi altri film in chat requests a new assessment. Refresh movie_history before continuing from the latest selection.

Scelgo replaces one pending choice for the current viewer. Offer review_choice on return. Only explicit viewing or feedback suppresses a title. Skipping the reminder clears only the matching choice. The additive pending_choice table is created on startup. Free-text prefer, remembered, directions and assessment evidence are omitted from new database records. Explicit avoid, structured filters and session search strategies still need cinematic inputs. Existing rows are untouched.

Run make test-widget with Docker for isolated DOM tests. Check a real ChatGPT client after refreshing tools for host permissions, card sizing, follow-up delivery and automatic continuation. Widget action telemetry uses fixed event names and hashed run references with the existing opt-in tracer.

## Retrieval

After a release, refresh tools in ChatGPT and check srs_ping. For a raw lookup pass this optional filters object to discover_available_movies along with country and provider_ids. The same object works in start_recommendation.

```json
{"filters":{"director":"Paul Thomas Anderson","year_from":1990,"year_to":2025}}
```

The director must have a Director credit. Use actor for cast, min_rating (0–10), min_votes, original_language (two lowercase letters), keyword (exact English name), or similar_to with an optional similar_year. Similarity uses TMDB's similar movies as candidates and excludes the reference movie. Filters combine with the existing provider, genre and runtime constraints. A year range includes both endpoints. Names and titles require an unambiguous exact match ignoring case. No fuzzy fallback.

## How a recommendation works

### MCP and error handling

`src/srs/server.py` wires dependencies and starts FastMCP. `src/srs/presentation/tools.py` registers tools and maps expected domain problems to status, code and action. Unexpected exceptions remain MCP errors with masked client details. Local mode allows connectivity checks without a catalog token. Remote mode requires the token at startup.

### Search and candidate selection

The application runs up to four parallel TMDB queries, sampling up to 50 films per strategy. It smooths votes toward 6/10 with 200 prior votes, adjusts for genre affinity and penalizes repeated genres. Round-robin deduplication targets 12 per strategy with refill up to 15 and 48 total. Sparse searches can return fewer. Raw discover_available_movies remains capped at five.

### Ranking and streaming checks

Discover queries restrict country, providers and subscription type upstream. Similarity needs separate availability checks, bounded to 24 candidates per strategy. Final ranking validates IDs, applies fit and novelty weights, rejects weak and excluded matches, and checks individual offers before returning up to sixteen films in rank order, with up to six offer checks in flight. Missing offers are skipped.

The widget stages choices locally. Automatic saving calls mark_movies_seen directly and preserves existing reactions. Passa skips locally. Dettagli and Simili send one explicit chat request. Changing direction requires submitting the options. Host approval may still be required. On a stale run, match session_id in movie_history and use active_run_id to replan while the session is live. Text-only clients can use the same tools.

### History and taste

PostgreSQL stores confirmed settings, completed requests, ranked IDs, titles, genres, strategy indices, scores and explicit reactions. The taste profile is derived from up to 40 recent reactions. It returns up to 15 judgments with aspects. For personalized rankings with qualitative feedback the tool returns fit_guidance. ChatGPT weighs relevant details in fit. The server keeps numeric ranking unchanged. Traces count judgments with aspects without recording their text.

The server never persists remembered hints or model evidence. Search plans and candidate pools are temporary. Sessions survive restarts, expire after 30 minutes of inactivity and are cleaned up on the next session write. State and run IDs guard concurrent completion.

### ChatGPT instructions

[Skill](../plugin/skills/recommend-movies/SKILL.md) describes the conversational workflow. Server instructions provide a shorter fallback. Pushing code does not install a Skill in ChatGPT.

## Remote use

See [deployment and SQL access](deployment.md) for invitation-only Google OAuth, Render, Neon and local Adminer. Local Compose is unauthenticated and must stay on loopback. Run make db-ui to open the SQL frontend on port 8081.

This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability data provided by JustWatch via TMDB.
