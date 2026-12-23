-- Extend only the next staging schema. Existing active/previous datasets stay
-- intact; activation uses the existing validated atomic schema swap.
CREATE OR REPLACE FUNCTION talewiki_admin.create_calculation_schema(target_schema text)
RETURNS void
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $func$
BEGIN
    IF target_schema NOT IN ('talewiki_staging', 'talewiki_active') THEN
        RAISE EXCEPTION 'unexpected knowledge schema: %', target_schema;
    END IF;
    EXECUTE format('CREATE TABLE IF NOT EXISTS %I.calc_definitions (
        definition_key text PRIMARY KEY CHECK (definition_key = ''default''),
        document jsonb NOT NULL CHECK (jsonb_typeof(document) = ''object''),
        content_hash text NOT NULL CHECK (content_hash ~ ''^[a-f0-9]{64}$'')
    )', target_schema);
    PERFORM talewiki_admin.grant_reader(target_schema);
END
$func$;
