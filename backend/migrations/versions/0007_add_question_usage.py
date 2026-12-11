"""Question usage, for the daily question limit (no question or answer text is stored)."""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("question_usage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("provider", sa.String(32)),
        sa.Column("model", sa.String(64)),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("fallback_reason", sa.String(32)),
        sa.Column("prompt_tokens", sa.Integer()),
        sa.Column("completion_tokens", sa.Integer()),
        sa.Column("top_score", sa.Float()),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.CheckConstraint("outcome IN ('answered', 'quoted', 'not_found')", name="ck_question_usage_outcome"),
    )
    op.create_index("ix_question_usage_user_created", "question_usage", ["user_id", "created_at"])


def downgrade():
    op.drop_table("question_usage")
