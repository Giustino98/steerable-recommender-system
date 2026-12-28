# Steerable Recommender System (SRS)

M0 — proof of concept for a user-centric film recommender embedded in ChatGPT.

## Objective

Validate (1) private MCP connection, (2) model-mediated use of existing non-sensitive preferences, (3) streaming availability in Italy. No LLM inference or frontend is hosted by SRS. There is no direct access to ChatGPT memory, no ranking algorithm, and no user database.

## Quickstart (macOS / Docker Desktop)

From the repository folder:

```bash
cp .env.example .env  # only on first run; leave token blank for ping/probe
docker compose up --build
```

Endpoint: `http://localhost:8787/mcp`. In another terminal, launch the MCP Inspector:

```bash
npx @modelcontextprotocol/inspector@latest
```

Select **Streamable HTTP**, enter the endpoint, connect and call `srs_ping`. Docker publishes only on loopback. Inspector requires Node.js.

### Connect to ChatGPT

For a short test, expose your local port using a supported secure MCP tunnel or ngrok:

```bash
ngrok http 8787
```

In ChatGPT web: Plugins → + → Add custom MCP server. Name it `Steerable M0`, use the HTTPS tunnel URL ending in `/mcp`, configure authentication, create the private plugin. For this throwaway unauthenticated PoC only, use no authentication if the UI permits. Select `@Steerable M0` in a fresh chat and ask it to call `srs_ping` and show the actual result. If your account requires Work, select it. Follow the [official quickstart](https://developers.openai.com/plugins/quickstart) and [MCP guide](https://developers.openai.com/api/docs/guides/custom-mcp-server).

**Security:** A public tunnel to this server has no server-side authentication. Use only briefly, with synthetic inputs, no live token if testing ping/probe, and stop the tunnel immediately after tests. Do not share its URL or use this configuration in production. For the live catalog test, prefer the local Inspector; before remote testing with credentials add proper authentication and rate limiting. No code logs the intent payload, but ChatGPT/tunnel/provider infrastructure may retain its own logs. Never send raw memory or personal/sensitive data. Stop Docker with `docker compose down`.

## Streaming availability (optional)

Obtain a TMDB API Read Access Token from https://www.themoviedb.org/settings/api, put it in `.env`, then recreate the container (`docker compose up -d --force-recreate`). Call `list_streaming_providers` with country `IT` and then `discover_available_movies` using the returned provider IDs. Results are filtered by subscription availability (`flatrate`) and checked against per-film provider data. No direct playback links or entitlement checks are claimed. No fake live fallback. Only the first requested candidates are checked; fewer may be returned. Respect [TMDB terms and attribution](https://developer.themoviedb.org/docs/faq) and JustWatch attribution before publication.

## Tests

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[test]'
python -m pytest -q
```

See `docs/feasibility.md` for cross-chat context and negative-control procedures. Mocked tests do not establish live catalog correctness. Docker Agent is optional; coding agents can use `AGENTS.md` for project guidance.

## Structure

- `srs/server.py`: four read-only MCP tools, Streamable HTTP.
- `srs/core.py`: context probe and input validation.
- `srs/catalog.py`: optional TMDB integration.
- `tests/`: unit tests and in-process MCP smoke test.
- `docs/feasibility.md`: experiment protocol.
- `Dockerfile`, `compose.yaml`: local deployment.

Future: evaluation and ranking (M1/M2), MCP Apps UI (M3), production auth/hosting and review (M4). No production deployment is included.

## Reproducible M0 checks

With the token **unset**, start Compose and test the running endpoint without installing a client on your host.

```bash
docker compose up -d --build
docker compose exec -T srs python - < scripts/smoke.py
docker compose down
```

The check lists the four tools, verifies a synthetic echo and an empty probe, and expects errors for out-of-range input and both unauthenticated catalog queries. Run it before configuring TMDB. GitHub Actions also runs the unit and in-process tests. A passing run verifies the server and its HTTP transport. ChatGPT tool selection, cross-chat recall and live availability are separate experiments.

For native development without Docker, install the test dependencies as above. Run `python -m srs.server` in one activated terminal and `python scripts/smoke.py` in another. Native execution binds to loopback by default. Keep the token unset for this test.
