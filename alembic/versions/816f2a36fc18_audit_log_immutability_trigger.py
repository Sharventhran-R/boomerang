"""audit_log_immutability_trigger

Revision ID: 816f2a36fc18
Revises: 50ec65ec070d
Create Date: 2026-11-29 18:20:48.866407

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "816f2a36fc18"
down_revision: str | Sequence[str] | None = "50ec65ec070d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema: enforce append-only immutability on security_audit_logs."""
    op.execute("""
    CREATE OR REPLACE FUNCTION prevent_security_audit_log_modification()
    RETURNS TRIGGER AS $$
    BEGIN
        RAISE EXCEPTION 'Security audit logs are append-only and immutable. '
                        'UPDATE and DELETE operations are forbidden.';
    END;
    $$ LANGUAGE plpgsql;
    """)

    op.execute("""
    DROP TRIGGER IF EXISTS trg_security_audit_logs_immutable ON security_audit_logs;
    """)

    op.execute("""
    CREATE TRIGGER trg_security_audit_logs_immutable
    BEFORE UPDATE OR DELETE ON security_audit_logs
    FOR EACH ROW
    EXECUTE FUNCTION prevent_security_audit_log_modification();
    """)


def downgrade() -> None:
    """Downgrade schema: drop immutability trigger and function."""
    op.execute("""
    DROP TRIGGER IF EXISTS trg_security_audit_logs_immutable ON security_audit_logs;
    """)
    op.execute("""
    DROP FUNCTION IF EXISTS prevent_security_audit_log_modification();
    """)
