CREATE TABLE users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    subject text NOT NULL UNIQUE
);
CREATE TABLE searches (
    sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    run_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    request jsonb NOT NULL,
    results jsonb NOT NULL,
    session_id text,
    round_number int,
    UNIQUE (user_id, run_id)
);
CREATE INDEX recent_searches ON searches (user_id, sequence DESC);
CREATE TABLE feedback (
    user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    tmdb_id bigint NOT NULL,
    reaction text NOT NULL CHECK (reaction IN ('liked','disliked','seen','skip')),
    external_movie jsonb,
    aspects jsonb NOT NULL DEFAULT '{}',
    updated_at timestamptz NOT NULL DEFAULT now(),
    run_id text,
    PRIMARY KEY (user_id, tmdb_id),
    FOREIGN KEY (user_id,run_id) REFERENCES searches(user_id,run_id)
);
CREATE TABLE pending_choice (
    user_id bigint PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    run_id text NOT NULL,
    tmdb_id bigint NOT NULL,
    FOREIGN KEY (user_id,run_id) REFERENCES searches(user_id,run_id)
);
CREATE TABLE user_settings (
    user_id bigint PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    settings jsonb NOT NULL
);
CREATE TABLE recommendation_sessions (
    user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    session_id text NOT NULL,
    run_id text NOT NULL,
    state text NOT NULL CHECK (state IN ('assessing','presented')),
    payload jsonb NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (user_id,session_id),
    UNIQUE (user_id,run_id)
);
CREATE INDEX sessions_expiry ON recommendation_sessions (expires_at);
