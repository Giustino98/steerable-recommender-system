# Deploy the single-owner pilot

Use one Render web service and one Neon database. Local Docker and cloud history are independent. There is no automatic data transfer.

## Neon

1. Create a Free project in a nearby region (for example Frankfurt). In Connect choose the primary branch, database and a role with permission to create tables there.
2. Copy the direct Postgres connection string including the TLS settings. Preserve sslmode=require and channel_binding=require if supplied. Store it only as DATABASE_URL in Render. No migration command is needed on a new database.
3. After the first successful startup use Tables or SQL Editor in the same branch and database. Do not expose Adminer to the internet.

## GitHub and Render

1. In GitHub Settings → Developer settings → OAuth Apps create a dedicated OAuth App. Use the planned Render origin as Homepage URL and append /auth/callback for the authorization callback. If Render assigns a different hostname, update both URLs before connecting ChatGPT. Leave Device Flow off. Generate a client secret. No repository permissions are requested by the application.
2. In Render choose New → Web Service, connect the private GitHub repository, select main, Docker and the root Dockerfile. Leave root directory and Docker Command blank. Choose one paid instance near Neon. Use the default TCP health check. The protected /mcp endpoint returns 401 to anonymous requests.
3. Under Environment enter the following secrets and settings directly. Keep the local .env private. Never pass these in a chat or a tool call.

| Key | Value |
|---|---|
| DATABASE_URL | Neon connection string |
| TMDB_READ_TOKEN | TMDB API read access token |
| GITHUB_CLIENT_ID | OAuth App client ID |
| GITHUB_CLIENT_SECRET | OAuth App client secret |
| GITHUB_OWNER_ID | Numeric ID of the sole allowed GitHub account, obtainable at https://api.github.com/users/YOUR_LOGIN in the id field |
| JWT_SIGNING_KEY | Generate once with openssl rand -hex 32 and retain across deployments |

Render provides RENDER_EXTERNAL_URL and PORT. SRS_MODE defaults to remote. Local mode is rejected on Render. Keep one process because unfinished searches are in memory. Configure automatic deployments after CI passes or deploy manually.

4. Deploy. Verify the actual URL matches the GitHub OAuth callback. Visit /.well-known/oauth-authorization-server on that host to check OAuth discovery. An unauthenticated POST to /mcp must return 401.
5. Register https://YOUR-SERVICE.onrender.com/mcp as a remote MCP server in ChatGPT with OAuth and dynamic client registration. The GitHub secret belongs only on Render. ChatGPT redirects to the server, which authenticates through GitHub. Approve with the owner account. The ChatGPT callback and the GitHub callback are separate.
6. Install the recommend-movies Skill from plugin/skills/recommend-movies alongside the server using the plugin editor. Refresh tools. Test srs_ping, movie_history and a recommendation, then verify the saved results. The old M0 tunnel is unrelated.

FastMCP stores encrypted OAuth state on disk. A replacement of the ephemeral filesystem may require reconnecting ChatGPT. The Neon history survives. For durable authorization across redeployments attach a persistent disk at /home/srs/.fastmcp, writable by UID 10001, and keep the signing key stable. Never publish the local Compose service through a tunnel.

## Inspect data

For local use run make db-ui and open http://127.0.0.1:8081. Choose PostgreSQL, server db, user srs, password local-dev-only and database srs. Use make db-ui-stop when finished. The local user can change or delete data. Adminer runs only on demand.

Use these queries in Adminer or Neon SQL Editor.

```sql
SELECT created_at, request, results
FROM searches ORDER BY sequence DESC LIMIT 10;

SELECT tmdb_id, reaction FROM feedback ORDER BY tmdb_id;

SELECT s.created_at, film->>'title' AS title, f.reaction
FROM searches AS s
CROSS JOIN LATERAL jsonb_array_elements(s.results) AS film
LEFT JOIN feedback AS f ON f.tmdb_id = (film->>'tmdb_id')::bigint
ORDER BY s.sequence DESC LIMIT 20;
```

The last query displays the latest reaction, even if the recommendation was made earlier.
