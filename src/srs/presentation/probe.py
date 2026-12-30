from srs.domain.errors import InvalidInput


def context_probe(
    themes: list[str],
    tone: str | None = None,
    discovery: int | None = None,
    max_runtime: int | None = None,
) -> dict:
    if len(themes) > 8 or any(not t.strip() or len(t) > 60 for t in themes):
        raise InvalidInput(
            "Use at most 8 short, non-sensitive film themes (1–60 characters)."
        )
    if tone is not None and (not tone.strip() or len(tone) > 60):
        raise InvalidInput("Tone must be a short film descriptor.")
    if discovery is not None and not 0 <= discovery <= 100:
        raise InvalidInput("Discovery must be 0–100.")
    if max_runtime is not None and not 1 <= max_runtime <= 600:
        raise InvalidInput("Runtime must be 1–600 minutes.")
    return {
        "status": "ok",
        "received": {
            "themes": themes,
            "tone": tone,
            "discovery": discovery,
            "max_runtime": max_runtime,
        },
        "note": "Echo of model-supplied arguments only; not a direct memory read.",
    }
