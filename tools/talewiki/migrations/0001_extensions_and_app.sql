-- TaleWiki redesign: extensions and the persistent `app` schema.
-- Idempotent: the ingest job applies this before every load, and it can also
-- be applied manually with psql. Knowledge data lives in the swappable
-- talewiki_staging / talewiki_active schemas (see 0002); user, usage and
-- feedback data lives here so a knowledge dataset swap never deletes it.
-- No roles or passwords are created here. If a `talewiki_reader` role
-- already exists (created out of band for the BFF), it is granted the
-- minimum access it needs; otherwise grants are skipped.

CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA IF NOT EXISTS app;
REVOKE ALL ON SCHEMA app FROM PUBLIC;

CREATE TABLE IF NOT EXISTS app.users (
    firebase_uid text PRIMARY KEY,
    role text NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'trusted', 'admin')),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
    daily_limit integer CHECK (daily_limit IS NULL OR daily_limit >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz
);
CREATE INDEX IF NOT EXISTS users_status_role_idx ON app.users (status, role);

-- usage_date is the Asia/Tokyo calendar date; the BFF computes it.
CREATE TABLE IF NOT EXISTS app.usage_daily (
    firebase_uid text NOT NULL REFERENCES app.users (firebase_uid) ON DELETE CASCADE,
    usage_date date NOT NULL,
    ask_count integer NOT NULL DEFAULT 0 CHECK (ask_count >= 0),
    input_tokens bigint NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens bigint NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    rejected_count integer NOT NULL DEFAULT 0 CHECK (rejected_count >= 0),
    PRIMARY KEY (firebase_uid, usage_date)
);
CREATE INDEX IF NOT EXISTS usage_daily_date_idx ON app.usage_daily (usage_date);

CREATE TABLE IF NOT EXISTS app.usage_global_daily (
    usage_date date PRIMARY KEY,
    ask_count integer NOT NULL DEFAULT 0 CHECK (ask_count >= 0),
    input_tokens bigint NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens bigint NOT NULL DEFAULT 0 CHECK (output_tokens >= 0)
);

-- Question/answer text is stored only when the user explicitly attaches it
-- (included_question / included_answer). Candidate entities are kept as
-- stable keys as well as numeric ids because numeric ids change whenever a
-- new knowledge dataset is swapped in.
CREATE TABLE IF NOT EXISTS app.ask_feedback (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    firebase_uid text NOT NULL REFERENCES app.users (firebase_uid) ON DELETE CASCADE,
    rating text NOT NULL CHECK (rating IN ('good', 'bad')),
    category text CHECK (category IS NULL OR category IN ('missing', 'wrong', 'old', 'citation', 'other')),
    comment text,
    candidate_entity_ids bigint[] NOT NULL DEFAULT '{}',
    candidate_entity_keys text[] NOT NULL DEFAULT '{}',
    dataset_version text,
    model text,
    included_question text,
    included_answer text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ask_feedback_created_idx ON app.ask_feedback (created_at);
CREATE INDEX IF NOT EXISTS ask_feedback_category_created_idx ON app.ask_feedback (category, created_at);

-- Runtime switches and limits (kill switch, global cap, model ids).
-- Never store secrets here.
CREATE TABLE IF NOT EXISTS app.app_config (
    key text PRIMARY KEY,
    value jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO app.app_config (key, value) VALUES
    ('ask_enabled', 'true'::jsonb),
    ('global_daily_limit', '300'::jsonb),
    ('daily_limits', '{"user": 100, "trusted": 100, "admin": 0}'::jsonb)
ON CONFLICT (key) DO NOTHING;
-- daily_limits admin 0 means unlimited (no per-user or global cap).
-- Move databases still holding the previous seed (user 20 / admin 100)
-- to the current limits; a hand-tuned value is left untouched.
UPDATE app.app_config
SET value = '{"user": 100, "trusted": 100, "admin": 0}'::jsonb,
    updated_at = now()
WHERE key = 'daily_limits'
  AND value = '{"user": 20, "trusted": 100, "admin": 100}'::jsonb;

-- BFF runtime role: read/write app data only. Knowledge-schema SELECT is
-- granted per schema by talewiki_admin.grant_reader (0002).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'talewiki_reader') THEN
        GRANT USAGE ON SCHEMA app TO talewiki_reader;
        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO talewiki_reader;
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO talewiki_reader;
    END IF;
END
$$;
