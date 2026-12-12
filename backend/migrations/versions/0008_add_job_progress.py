"""Job progress (step and counts) and start time, for visible progress and measured job durations."""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("processing_jobs", sa.Column("started_at", sa.DateTime(timezone=True)))
    op.add_column("processing_jobs", sa.Column("step", sa.String(32)))
    op.add_column("processing_jobs", sa.Column("progress_done", sa.Integer()))
    op.add_column("processing_jobs", sa.Column("progress_total", sa.Integer()))


def downgrade():
    for column in ("progress_total", "progress_done", "step", "started_at"):
        op.drop_column("processing_jobs", column)
