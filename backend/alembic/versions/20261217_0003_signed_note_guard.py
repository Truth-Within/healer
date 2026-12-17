"""signed clinical notes are immutable at the database level

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-17
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION clinical_notes_signed_immutable() RETURNS trigger AS $$
        BEGIN
            IF OLD.status = 'signed' THEN
                RAISE EXCEPTION 'signed clinical notes are immutable';
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_clinical_notes_signed_immutable
        BEFORE UPDATE OR DELETE ON clinical_notes
        FOR EACH ROW EXECUTE FUNCTION clinical_notes_signed_immutable();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_clinical_notes_signed_immutable ON clinical_notes")
    op.execute("DROP FUNCTION IF EXISTS clinical_notes_signed_immutable()")
