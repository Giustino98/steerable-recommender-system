LOCK TABLE public.searches, public.feedback, public.pending_choice,
    public.user_settings, public.recommendation_sessions IN ACCESS EXCLUSIVE MODE;

CREATE TABLE users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    subject text NOT NULL UNIQUE
);
INSERT INTO users(subject) VALUES ('legacy');

DO $$
DECLARE
    relation_name text;
BEGIN
    FOREACH relation_name IN ARRAY ARRAY['searches','feedback','pending_choice','user_settings','recommendation_sessions']
    LOOP
        EXECUTE format('ALTER TABLE public.%I SET SCHEMA cinema', relation_name);
        EXECUTE format('ALTER TABLE %I ADD COLUMN user_id bigint REFERENCES users ON DELETE CASCADE', relation_name);
        EXECUTE format('UPDATE %I SET user_id=(SELECT id FROM users)', relation_name);
        EXECUTE format('ALTER TABLE %I ALTER COLUMN user_id SET NOT NULL', relation_name);
    END LOOP;
END $$;

ALTER TABLE searches DROP CONSTRAINT searches_run_id_key,
    ADD UNIQUE (user_id,run_id);
CREATE INDEX recent_searches ON searches (user_id, sequence DESC);
ALTER TABLE feedback DROP CONSTRAINT feedback_pkey, ADD PRIMARY KEY (user_id,tmdb_id),
    ADD FOREIGN KEY (user_id,run_id) REFERENCES searches(user_id,run_id);
ALTER TABLE pending_choice DROP COLUMN singleton, ADD PRIMARY KEY (user_id),
    ADD FOREIGN KEY (user_id,run_id) REFERENCES searches(user_id,run_id);
ALTER TABLE user_settings DROP COLUMN singleton, ADD PRIMARY KEY (user_id);
ALTER TABLE recommendation_sessions DROP CONSTRAINT recommendation_sessions_pkey,
    DROP CONSTRAINT recommendation_sessions_run_id_key,
    ADD PRIMARY KEY (user_id,session_id), ADD UNIQUE (user_id,run_id);
