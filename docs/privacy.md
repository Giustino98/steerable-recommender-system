# What the cinema beta stores

Sign in with an invited Google account. The server checks your verified email against the invitation list and uses your stable Google account identifier to separate your history. The sign-in service also manages OAuth session credentials.

PostgreSQL stores your chosen subscriptions, search filters, movie selections and feedback. Active search pools expire after 30 minutes of inactivity. Expired pools are removed on a subsequent session write for that account. The rest of your history remains until deleted. The server processes arguments sent by ChatGPT and has no direct access to ChatGPT memory. Keep requests about films and avoid personal details.

The operator hosts the service on Render and Neon. Film searches go to TMDB, and the widget requests poster images from TMDB. Optional Langfuse tracing can include film identifiers, scores, reactions, operational metrics and session references. The operator should disclose whether tracing and title capture are enabled before inviting you.

To leave the beta, disconnect the plugin in ChatGPT and contact the person who invited you to remove access or request deletion. Disconnecting alone keeps your history. ChatGPT conversations, exported data, traces and backup retention are handled separately.
