"""v0.3.0: AI activity log (what the AI assistant was asked, what it replied and what the app did with it).

Only the user the work was done for can read their rows (RLS). Rows older than 90 days are removed by the daily job.

Revision ID: 0048
"""
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE ai_log (
        id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        household_id  uuid REFERENCES households(id) ON DELETE SET NULL,
        kind          text NOT NULL CHECK (kind IN ('categorise', 'receipt', 'insights', 'copilot', 'prices')),
        summary       text NOT NULL,
        model         text,
        instructions  text,
        asked         text,
        replied       text,
        result        jsonb,
        ok            boolean NOT NULL DEFAULT true,
        ms            int,
        created_at    timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ai_log_user_time ON ai_log (user_id, created_at DESC);
    ALTER TABLE ai_log ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ai_log FORCE ROW LEVEL SECURITY;
    CREATE POLICY ai_log_own ON ai_log FOR ALL USING (user_id = app_uid()) WITH CHECK (user_id = app_uid());
    GRANT SELECT, INSERT, DELETE ON ai_log TO ft_app;

    CREATE FUNCTION purge_old_ai_log() RETURNS int
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public, pg_temp AS
    $$ DECLARE n int; BEGIN DELETE FROM ai_log WHERE created_at < now() - interval '90 days'; GET DIAGNOSTICS n = ROW_COUNT; RETURN n; END $$;
    REVOKE ALL ON FUNCTION purge_old_ai_log() FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION purge_old_ai_log() TO ft_app;
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS purge_old_ai_log(); DROP TABLE IF EXISTS ai_log")
