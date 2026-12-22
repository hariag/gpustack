"""Add an opt-in server-owned GPU launch protection marker."""

import sqlalchemy as sa
from alembic import op

revision = "b4359fca6624"
down_revision = "ad2c4b9e71d3"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("model_instances", sa.Column("organization_gpu_launch_marker", sa.JSON(), nullable=True))


def downgrade():
    if op.get_bind().execute(sa.text(
        "SELECT 1 FROM model_instances WHERE organization_gpu_launch_marker IS NOT NULL LIMIT 1"
    )).first():
        raise RuntimeError("Refusing to remove protected GPU launch markers")
    op.drop_column("model_instances", "organization_gpu_launch_marker")
