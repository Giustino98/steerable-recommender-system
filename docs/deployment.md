# Deploy the single-owner pilot

Use one Render web service and one Neon database. Local Docker and cloud history are independent. There is no automatic data transfer.

> Each deployment and database belongs to one viewer. GitHub OAuth admits only the configured owner. Do not extend the allowlist on a shared installation. The schema has a single set of subscriptions, choices and film reactions, and the history queries have no user scope.

## Neon

1. Create a Free project in a nearby region (for example Frankfurt). In Connect choose the primary branch, database and a role with permission to create tables there.
2. Copy the direct Postgres connection string including the TLS settings. Preserve sslmode=require and channel_binding=require if supplied. Store it only as DATABASE_URL in Render. No migration command is needed on a new database.
3. After the first successful startup use Tables or SQL Editor in the same branch and database. Do not expose Adminer to the internet.

## GitHub and Render

1. In GitHub Settings → Developer settings → OAuth Apps create a dedicated OAuth App. Use the planned Render origin as Homepage URL and append /auth/callback for the authorization callback. If Render assigns a different hostname, update both URLs before connecting ChatGPT. Leave Device Flow off. Generate a client secret. No repository permissions are requested by the application.
2. In Render choose New → Web Service, connect your GitHub repository, select main, Docker and the root Dockerfile. Leave root directory and Docker Command blank. Choose one paid instance near Neon. Use the default TCP health check. The protected /mcp endpoint returns 401 to anonymous requests.
3. Under Environment enter the following secrets and settings directly. Keep the local .env private. Never pass these in a chat or a tool call.

| Key | Value |
|---|---|
| DATABASE_URL | Neon connection string |
| TMDB_READ_TOKEN | TMDB API read access token |
| GITHUB_CLIENT_ID | OAuth App client ID |
| GITHUB_CLIENT_SECRET | OAuth App client secret |
| GITHUB_OWNER_ID | Numeric ID of the sole allowed GitHub account, obtainable at https://api.github.com/users/YOUR_LOGIN in the id field |
| JWT_SIGNING_KEY | Generate once with openssl rand -hex 32 and retain across deployments |

Render provides RENDER_EXTERNAL_URL and PORT. SRS_MODE defaults to remote. Local mode is rejected on Render. Keep one process for the private pilot. Startup adds session and settings tables and extends searches and feedback in place. The database role needs schema alteration rights. Keep Auto-Deploy set to Off after the initial setup. Follow the release workflow below.

4. Deploy. Verify the actual URL matches the GitHub OAuth callback. Visit /.well-known/oauth-authorization-server on that host to check OAuth discovery. An unauthenticated POST to /mcp must return 401.
5. Register https://YOUR-SERVICE.onrender.com/mcp as a remote MCP server in ChatGPT with OAuth and dynamic client registration. The GitHub secret belongs only on Render. ChatGPT redirects to the server, which authenticates through GitHub. Approve with the owner account. The ChatGPT callback and the GitHub callback are separate.
6. Install the recommend-movies Skill from plugin/skills/recommend-movies alongside the server using the plugin editor. Refresh tools. Test srs_ping, movie_history and a recommendation, then verify the saved results.

FastMCP stores encrypted OAuth state on disk. A replacement of the ephemeral filesystem may require reconnecting ChatGPT. The Neon history survives. For durable authorization across redeployments attach a persistent disk at /home/srs/.fastmcp, writable by UID 10001, and keep the signing key stable. Never publish the local Compose service through a tunnel.

## Inspect data

For local use run make db-ui and open http://127.0.0.1:8081. Choose PostgreSQL, server db, user srs, password local-dev-only and database srs. Use make db-ui-stop when finished. The local user can change or delete data. Adminer runs only on demand.

Use these queries in Adminer or Neon SQL Editor.

```sql
SELECT created_at, request, results
FROM searches ORDER BY sequence DESC LIMIT 10;

SELECT tmdb_id, reaction, aspects, updated_at FROM feedback ORDER BY updated_at DESC;
SELECT settings FROM user_settings;
SELECT state, expires_at, jsonb_array_length(payload->'pool') AS pool_size
FROM recommendation_sessions WHERE expires_at > now();

SELECT s.created_at, film->>'title' AS title, f.reaction
FROM searches AS s
CROSS JOIN LATERAL jsonb_array_elements(s.results) AS film
LEFT JOIN feedback AS f ON f.tmdb_id = (film->>'tmdb_id')::bigint
ORDER BY s.sequence DESC LIMIT 20;
```

The last query displays the latest reaction, even if the recommendation was made earlier.

## Release to production

Disable Auto-Deploy in Render and store the private Deploy Hook in the repository Actions secret `RENDER_DEPLOY_HOOK`. If the hook is rotated, update that secret. Never put its value in a commit.

1. Merge the reviewed pull request into main and check GitHub Actions. Pushes, pull requests and manual runs only verify code.
2. Open Releases → Draft a new release. Choose a new tag targeting the desired main commit containing this workflow. Confirm the commit before publishing. Publish directly as a stable release. A tag alone, a draft or a published prerelease cannot deploy. For a previously published preview, create a fresh stable release with a new tag.
3. Actions checks the tagged commit belongs to main and repeats the checks on that exact SHA. Only a successful verification permits the deploy request. Publish one release at a time.
4. An accepted request means Render has started or queued the build. In Render → Deploys confirm Live and match the SHA. If the build fails, check logs before retrying. To roll back, use Render's rollback to the previous successful deploy.
5. For tool metadata, schema or authentication changes, open Steerable Cinema settings in ChatGPT and refresh tools. Backend-only changes take effect at the same endpoint. Reconnect if the OAuth session expired.

## Optional telemetry and examples

Set both LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY for a Langfuse Cloud EU project in Render or local .env. Omit both to disable export. Providing only one fails startup. The dedicated OpenTelemetry provider batches only application spans to https://cloud.langfuse.com/api/public/otel/v1/traces.

### Reading a recommendation in Langfuse

Open Sessions, choose a recommendation session and follow the round numbers. Each incoming MCP call has a separate root tool observation. Open it in the trace tree to inspect the nested work. Client-side reasoning and elapsed time between calls are outside the server. No generation span is fabricated. A fresh start without previous_run_id creates a separate session even in the same chat. A short fingerprint of the opaque run ID links responses to follow-ups, including stale references that cannot be mapped to a session.

- Under mcp.start_recommendation, expand retrieval.plan. Each tmdb.strategy has its own TMDB request spans. Inspect ordered candidate IDs, the combined pool and zero-based strategy indices. Profile reads report counts only.
- Under mcp.finish_recommendation, ranking.validate pairs each submitted ID with fit, novelty and exclusion flags. Its output shows all eligible IDs in order, weighted scores and exclusions. tmdb.confirm_availability shows which IDs were checked, unavailable or returned. A successful response is not proof of viewing.
- Session loads and writes expose state transitions. Expected domain problems are warnings. Unexpected failures record the exception class without its message, stack or upstream payload.
- The number of observations increases with TMDB traffic. Check usage before scaling the pilot. Only new observations carry these fields.

With tracing enabled, catalog IDs, strategy indices, ranking scores, operational counts, timings, reaction categories and opaque session links go to Langfuse. Catalog IDs can be resolved to titles. Set SRS_TRACE_CATALOG_TITLES=true to include the catalog titles directly in pool and ranking details. Leave it unset to omit them. Chat text, user-supplied descriptors, keyword values, provider names, raw run IDs, evidence, account IDs, raw exceptions and OAuth credentials are excluded. Review data retention and user consent before expanding the pilot.

For an on-demand, read-only JSONL snapshot run `make export-examples > examples.jsonl` locally. For a separate database run `python scripts/export_examples.py` with DATABASE_URL in a trusted process environment and psycopg installed. This exports scored recommendations linked to explicit feedback, omitting identifiers, timestamps and free text. Treat exports as private. No automatic external upload or evaluation jobs are enabled.
