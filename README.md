# Steerable Cinema

[![CI](https://github.com/Giustino98/steerable-recommender-system/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Giustino98/steerable-recommender-system/actions/workflows/ci.yml)
[Releases](https://github.com/Giustino98/steerable-recommender-system/releases) · [How it works](docs/architecture.md) · [Connect ChatGPT](docs/deployment.md) · [Contribute](CONTRIBUTING.md)

![A moonlit road through the mountains](docs/cinema.svg)

**Find a movie you can stream tonight.** Tell ChatGPT what you're in the mood for, browse a stack of films and steer the next round.

> “Something tense, under two hours, on the services I already pay for.”
>
> “Keep the atmosphere. Less violence.”
>
> “I've seen the first one. I loved the soundtrack.”

- **Steer the search.** ChatGPT interprets your request. The MCP server ranks candidates and checks subscription offers in your country.
- **Browse instantly.** Swipe, click either side of the card or use the arrow keys. The whole selection is ready to explore without another model call.
- **Remember what mattered.** Save subscriptions, mark films as seen and record what you liked or disliked. Skip a film for tonight without giving it a negative rating.

**Private beta.** Invited viewers sign in with Google. Each account has its own subscriptions, history, active searches and feedback. Local Docker uses one local identity. The server has no direct access to ChatGPT memory and needs no separate model API key. The widget is in Italian.

## Run locally

With Docker Compose and Make installed, run these commands from the repository root.

```sh
cp -n .env.example .env
make up
make smoke
```

Connect MCP Inspector to `http://127.0.0.1:8787/mcp` over Streamable HTTP and call `srs_ping`. For live searches, set `TMDB_READ_TOKEN` in `.env` and rerun `make up`.

Keep the unauthenticated local server on loopback. To use it from ChatGPT, follow the [OAuth deployment guide](docs/deployment.md) and install the [movie skill](plugin/skills/recommend-movies/SKILL.md).

---

This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability data provided by JustWatch via TMDB.
