"""Flag job extension clashes for admin review

Revision ID: 0003_job_extension_clash
Revises: 0002_managed_worker
Create Date: 2026-12-27

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_job_extension_clash"
down_revision: Union[str, Sequence[str], None] = "0002_managed_worker"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column(
            "extension_clash",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    # A deliberate extension may overlap the worker's next job. Keep the
    # exclusion constraint for normal jobs, but let an admin-flagged clash row
    # exist until the admin resolves it (application checks still treat flagged
    # jobs as busy).
    op.execute("ALTER TABLE jobs DROP CONSTRAINT no_overlap")
    op.execute(
        """
        ALTER TABLE jobs ADD CONSTRAINT no_overlap EXCLUDE USING gist (
          worker_id WITH =,
          busy_range(starts_at, ends_at) WITH &&
        ) WHERE (
          status IN ('accepted','priced','approved')
          AND NOT worker_done
          AND NOT extension_clash
        );
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE jobs DROP CONSTRAINT no_overlap")
    op.execute(
        """
        ALTER TABLE jobs ADD CONSTRAINT no_overlap EXCLUDE USING gist (
          worker_id WITH =,
          busy_range(starts_at, ends_at) WITH &&
        ) WHERE (status IN ('accepted','priced','approved') AND NOT worker_done);
        """
    )
    op.drop_column("jobs", "extension_clash")
