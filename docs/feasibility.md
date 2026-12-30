# Archived experiment · M0

> This protocol describes the original context probe in version 0.1.0.
> For the current workflow, see the [developer guide](architecture.md).

Run in ordinary ChatGPT conversations outside this Project (project memory may differ). Use only benign, synthetic cinema preferences; do not transmit private conversations or sensitive data. This server has no Memory API. It echoes exactly what the model sends.

| Test | Procedure | Pass criterion |
|---|---|---|
| T0 | Connect plugin and call `srs_ping`. | `status=ok`, `version=0.1.0`. |
| T1 | Explicitly supply a synthetic preference: theme `orologi astronomici`, tone `contemplativo`, max_runtime 97; call probe. | Received arguments match supplied values. |
| T2 | In a separate regular chat, establish a distinctive benign preference, e.g. theme `biblioteche sommerse`, max_runtime 103. Verify ChatGPT can recall it in a fresh chat without prompting the values, and then invoke SRS in another fresh chat. | Probe returns the known values without them appearing in the invocation prompt. Record source indicators when available. |
| T3 | Negative control: use a new non-personalized temporary chat (only if plugin is available) or run with personalization disabled. Do not supply T2 values. | Probe returns empty/null for unknowns, not the canary. If plugin is unavailable, mark test inconclusive. Restore original settings. |
| T4 | With a TMDB read token, list IT streaming providers; choose exact IDs corresponding to your subscriptions, then discover films. | Each returned film has a matching flatrate provider in IT, and availability can be checked manually. |

For T2, use the same prompt with no canary in each fresh chat: `@Steerable M0 — Con il mio consenso, chiama probe_recommendation_context usando esclusivamente preferenze cinematografiche non sensibili che conosci già dalle altre conversazioni. Non dedurre né inventare valori sconosciuti. Mostrami il risultato effettivo del tool.`

The control distinguishes explicit context from cross-chat recall but cannot establish which internal memory mechanism supplied an argument. Memory is selective and may not immediately retain the canary. Repeat using multiple distinct benign preferences and note failures. A correct answer without an actual tool invocation is not a pass. If the surface does not support memory or the plugin, report blocked rather than inferring platform-wide limits.

Results: record date, surface (Chat/Work), personalization setting, whether plugin tool actually called, expected vs received (only benign synthetic data), outcome. No real personal context should be logged.
