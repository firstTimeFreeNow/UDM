-- Persistent replay counters only; no question, answer or collected inputs.
-- This schema survives dataset swaps. Applied by the existing ingest job.
CREATE TABLE IF NOT EXISTS app.calculation_sessions (
    session_id text PRIMARY KEY,
    firebase_uid text NOT NULL REFERENCES app.users(firebase_uid) ON DELETE CASCADE,
    rule_id text NOT NULL,
    definition_version text NOT NULL,
    definition_sha256 text NOT NULL CHECK (definition_sha256 ~ '^[a-f0-9]{64}$'),
    token_sha256 text NOT NULL CHECK (token_sha256 ~ '^[a-f0-9]{64}$'),
    continuation_count integer NOT NULL DEFAULT 0 CHECK (continuation_count >= 0),
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL CHECK (expires_at > created_at)
);
CREATE INDEX IF NOT EXISTS calculation_sessions_expiry_idx ON app.calculation_sessions(expires_at);
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'talewiki_reader') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON app.calculation_sessions TO talewiki_reader;
    END IF;
END
$$;
