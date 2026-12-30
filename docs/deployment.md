# Deploy the invitation-only beta

Run one Render web service and one dedicated Neon database. Keep local Compose on loopback with a separate database. A local instance has no authentication and must never point to a remote viewer database.

## Upgrade from 0.6.x

1. Before deploying, take a restorable Neon snapshot or branch. Rehearse on an isolated copy with external tracing off. Stop old writers during cutover. Check that the five existing tables are in `public` and that the deployment role owns them and may create a schema.
2. Set up Google below. Start with **only the owner's Gmail address** in both `GOOGLE_ALLOWED_EMAILS` and `LEGACY_OWNER_GMAIL`. For a non-Gmail owner, invite their Google address and use the independently verified Google subject in `LEGACY_OWNER_GOOGLE_SUB` instead of `LEGACY_OWNER_GMAIL`. Set these before the owner's first connection. Replace the old signing key once to invalidate the previous OAuth setup. Keep the new key stable.
3. At startup a transaction moves the five tables into `cinema`, assigns every old row to a reserved identity, and rebuilds the keys. A failed migration rolls back. Startup takes a transaction lock and skips completed migrations. New databases use the final schema directly. Existing local Compose data stays local.
4. Reconnect in ChatGPT through Google. Call `movie_history` and verify the prior history. The first personalized request matching the configured Google subject or verified Gmail address binds the reserved identity to that Google subject once. Other sign-ins always start separate histories. Remove the legacy owner setting after verification. An unset owner leaves legacy data quarantined. If an empty profile already exists for the intended owner, stop and reconcile manually before adding testers.
5. Add another invited Google account and verify an empty history. Save different subscriptions, rate the same film differently and check both accounts again. Confirm the second account cannot resume the first account's run.
6. Retire the old GitHub OAuth client credentials after successful cutover. GitHub remains the repository and release host.

**Rollback after successful migration** requires a compatible database. Stop writes, restore the pre-upgrade branch and point the old application and matching OAuth configuration at that branch. Rolling back only the application can create a separate empty history in `public`. Preserve the upgraded branch to reconcile any new data.

## Google and Render

1. Configure an external OAuth audience in [Google Auth Platform](https://console.cloud.google.com/auth/overview). For a testing project add the testers in Google as applicable. Create a **Web application** OAuth client with the exact authorized redirect URI `https://YOUR-SERVICE.onrender.com/auth/callback`. Request only OpenID and email. The app also checks its own invitation list.
2. Connect Render to the repository, branch `main`, using the root Dockerfile. Use one process and the default TCP health check. Turn off automatic deployment. Set the environment values in Render, never in the repository.

| Key | Value |
|---|---|
| DATABASE_URL | Dedicated Neon direct connection string, including TLS settings |
| TMDB_READ_TOKEN | TMDB API read access token |
| GOOGLE_CLIENT_ID | Google web client ID |
| GOOGLE_CLIENT_SECRET | Google web client secret |
| GOOGLE_ALLOWED_EMAILS | Required comma-separated list of invited Google account emails |
| LEGACY_OWNER_GMAIL | Optional one-time binding to the original owner's verified `@gmail.com` address, only for upgrades |
| LEGACY_OWNER_GOOGLE_SUB | Optional alternative to LEGACY_OWNER_GMAIL. Use the exact Google subject without a prefix. Never set both. |
| JWT_SIGNING_KEY | Random signing key. Generate with `openssl rand -hex 32` and store privately |

Render supplies `RENDER_EXTERNAL_URL` and `PORT`. Remote mode is the default. Keep the signing key and Google client secret on Render. An unauthenticated POST to `/mcp` must return 401. Check discovery at `/.well-known/oauth-authorization-server`.

## Connect a viewer

In ChatGPT web, add a custom MCP server under Plugins using `https://YOUR-SERVICE.onrender.com/mcp` with OAuth and dynamic client registration. Sign in with an invited account. ChatGPT's redirect to the MCP proxy is separate from Google's callback. Add the [recommendation skill](../plugin/skills/recommend-movies/SKILL.md) and check `srs_ping` for 0.7.2. Availability depends on ChatGPT account and workspace permissions.

FastMCP stores encrypted OAuth state on disk. A replacement of an ephemeral filesystem may require reconnecting ChatGPT. The Neon history survives. For durable authorization across redeployments attach a persistent disk at `/home/srs/.fastmcp`, writable by UID 10001, and keep the signing key stable.

## Inspect data

For local use run `make db-ui` and open http://127.0.0.1:8081. Choose PostgreSQL, server `db`, database and user `srs`, password `local-dev-only`. Stop with `make db-ui-stop`. Keep Adminer private.

In Neon SQL Editor use the `cinema` schema. The following example returns only the local viewer. For an authorized remote check, replace `local` with the exact stored subject privately.

```sql
SELECT s.created_at, film->>'title' AS title, f.reaction
FROM cinema.users u
JOIN cinema.searches s ON s.user_id = u.id
CROSS JOIN LATERAL jsonb_array_elements(s.results) AS film
LEFT JOIN cinema.feedback f ON f.user_id = u.id AND f.tmdb_id = (film->>'tmdb_id')::bigint
WHERE u.subject = 'local'
ORDER BY s.sequence DESC LIMIT 20;
```

## Privacy and offboarding

Share the [beta data summary](privacy.md) with invitees and supply an operator contact before onboarding. Revoke access by removing the address from the invitation list and restarting the service. This preserves existing history. For an authorized erasure, verify the subject independently and delete only its row in `cinema.users` in a reviewed transaction. Foreign keys cascade to all five tables. Handle OAuth state, backups, telemetry and any exports separately.

## Release to production

Disable Auto-Deploy in Render and store the private Deploy Hook in the repository Actions secret `RENDER_DEPLOY_HOOK`. If the hook is rotated, update that secret. Never put its value in a commit.

1. Merge the reviewed pull request into main and check GitHub Actions. Pushes, pull requests and manual runs only verify code.
2. Open Releases → Draft a new release. Choose a new tag targeting the desired main commit containing this workflow. Confirm the commit before publishing. Publish directly as a stable release. A tag alone, a draft or a published prerelease cannot deploy. For a previously published preview, create a fresh stable release with a new tag.
3. Actions checks the tagged commit belongs to main and repeats the checks on that exact SHA. Only a successful verification permits the deploy request. Publish one release at a time.
4. An accepted request means Render has started or queued the build. In Render → Deploys confirm Live and match the SHA. If the build fails, check logs before retrying. For a rollback across schema versions, follow the database rollback guidance above.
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

For an on-demand, read-only JSONL snapshot run `make export-examples > examples.jsonl` locally. For a separate database run `python scripts/export_examples.py` with DATABASE_URL and SRS_EXPORT_USER_ID (one authorized numeric viewer ID) in a trusted process environment and psycopg installed. This exports scored recommendations linked to explicit feedback, omitting identifiers, timestamps and free text. Treat exports as private. No automatic external upload or evaluation jobs are enabled.
