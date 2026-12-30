CREATE TABLE IF NOT EXISTS searches (
    sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id text UNIQUE NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    request jsonb NOT NULL,
    results jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback (
    tmdb_id bigint PRIMARY KEY,
    reaction text NOT NULL CHECK (reaction IN ('liked','disliked','seen','skip'))
);
ALTER TABLE feedback ADD COLUMN IF NOT EXISTS external_movie jsonb;
ALTER TABLE feedback ADD COLUMN IF NOT EXISTS aspects jsonb NOT NULL DEFAULT '{}';
ALTER TABLE feedback ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE feedback ADD COLUMN IF NOT EXISTS run_id text;
ALTER TABLE searches ADD COLUMN IF NOT EXISTS session_id text;
ALTER TABLE searches ADD COLUMN IF NOT EXISTS round_number int;
UPDATE feedback f SET run_id = (
    SELECT s.run_id FROM searches s
    WHERE s.results @> jsonb_build_array(jsonb_build_object('tmdb_id',f.tmdb_id))
    ORDER BY s.sequence DESC LIMIT 1
) WHERE f.run_id IS NULL AND f.external_movie IS NULL;
CREATE TABLE IF NOT EXISTS pending_choice (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    run_id text NOT NULL,
    tmdb_id bigint NOT NULL
);
CREATE TABLE IF NOT EXISTS user_settings (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    settings jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS recommendation_sessions (
    session_id text PRIMARY KEY,
    run_id text NOT NULL UNIQUE,
    state text NOT NULL CHECK (state IN ('assessing','presented')),
    payload jsonb NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_expiry ON recommendation_sessions (expires_at);
