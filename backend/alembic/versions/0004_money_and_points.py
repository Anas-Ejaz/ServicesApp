"""Money and points: ledgers, billing settings, top-up review

Revision ID: 0004_money_and_points
Revises: 0003_job_extension_clash
Create Date: 2026-12-28

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0004_money_and_points"
down_revision: Union[str, Sequence[str], None] = "0003_job_extension_clash"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_WALLET_KINDS_SQL = (
    "('free_credit','topup','commission','refund','reward_credit')"
)
NEW_WALLET_KINDS_SQL = (
    "('free_credit','topup','commission','refund','reward_credit','reward_reversal')"
)
POINT_KINDS_SQL = "('earned','redeemed','refunded')"


def upgrade() -> None:
    op.create_table(
        "platform_settings",
        sa.Column("id", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "standard_commission_percent",
            sa.Integer(),
            server_default=sa.text("10"),
            nullable=False,
        ),
        sa.Column(
            "loyalty_commission_percent",
            sa.Integer(),
            server_default=sa.text("7"),
            nullable=False,
        ),
        sa.Column(
            "loyalty_min_jobs",
            sa.Integer(),
            server_default=sa.text("30"),
            nullable=False,
        ),
        sa.Column(
            "loyalty_min_rating",
            sa.Numeric(precision=3, scale=2),
            server_default=sa.text("4.00"),
            nullable=False,
        ),
        sa.Column(
            "reward_points_required",
            sa.Integer(),
            server_default=sa.text("20"),
            nullable=False,
        ),
        sa.Column(
            "reward_discount_rupees",
            sa.Integer(),
            server_default=sa.text("100"),
            nullable=False,
        ),
        sa.Column(
            "free_credit_rupees",
            sa.Integer(),
            server_default=sa.text("500"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("id = 1", name="ck_platform_settings_single_row"),
        sa.CheckConstraint(
            "standard_commission_percent BETWEEN 0 AND 100",
            name="ck_platform_settings_standard_percent",
        ),
        sa.CheckConstraint(
            "loyalty_commission_percent BETWEEN 0 AND 100",
            name="ck_platform_settings_loyalty_percent",
        ),
        sa.CheckConstraint(
            "loyalty_commission_percent <= standard_commission_percent",
            name="ck_platform_settings_loyalty_not_above_standard",
        ),
        sa.CheckConstraint(
            "loyalty_min_jobs >= 0", name="ck_platform_settings_loyalty_min_jobs"
        ),
        sa.CheckConstraint(
            "loyalty_min_rating >= 0 AND loyalty_min_rating <= 5",
            name="ck_platform_settings_loyalty_min_rating",
        ),
        sa.CheckConstraint(
            "reward_points_required > 0",
            name="ck_platform_settings_reward_points_positive",
        ),
        sa.CheckConstraint(
            "reward_discount_rupees > 0",
            name="ck_platform_settings_reward_discount_positive",
        ),
        sa.CheckConstraint(
            "free_credit_rupees > 0",
            name="ck_platform_settings_free_credit_positive",
        ),
    )
    op.execute("INSERT INTO platform_settings (id) VALUES (1)")

    op.create_table(
        "worker_billing_overrides",
        sa.Column("worker_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("standard_commission_percent", sa.Integer(), nullable=True),
        sa.Column("loyalty_commission_percent", sa.Integer(), nullable=True),
        sa.Column("reward_points_required", sa.Integer(), nullable=True),
        sa.Column("reward_discount_rupees", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["worker_id"],
            ["workers.user_id"],
            name="worker_billing_overrides_worker_id_fkey",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("worker_id"),
        sa.CheckConstraint(
            "standard_commission_percent IS NULL OR "
            "standard_commission_percent BETWEEN 0 AND 100",
            name="ck_worker_billing_overrides_standard_percent",
        ),
        sa.CheckConstraint(
            "loyalty_commission_percent IS NULL OR "
            "loyalty_commission_percent BETWEEN 0 AND 100",
            name="ck_worker_billing_overrides_loyalty_percent",
        ),
        sa.CheckConstraint(
            "reward_points_required IS NULL OR reward_points_required > 0",
            name="ck_worker_billing_overrides_reward_points",
        ),
        sa.CheckConstraint(
            "reward_discount_rupees IS NULL OR reward_discount_rupees > 0",
            name="ck_worker_billing_overrides_reward_discount",
        ),
        sa.CheckConstraint(
            "num_nonnulls(standard_commission_percent, loyalty_commission_percent, "
            "reward_points_required, reward_discount_rupees) > 0",
            name="ck_worker_billing_overrides_not_empty",
        ),
    )

    op.add_column(
        "jobs",
        sa.Column(
            "reward_points_used",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "jobs", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(
        """
        UPDATE jobs
        SET completed_at = COALESCE(worker_done_at, created_at)
        WHERE status = 'completed' AND completed_at IS NULL
        """
    )
    op.create_check_constraint(
        "ck_jobs_discount_within_fee",
        "jobs",
        "discount >= 0 AND discount <= inspection_fee",
    )
    op.create_check_constraint(
        "ck_jobs_commission_non_negative",
        "jobs",
        "commission IS NULL OR commission >= 0",
    )
    op.create_check_constraint(
        "ck_jobs_reward_points_non_negative",
        "jobs",
        "reward_points_used >= 0",
    )
    op.create_index(
        "ix_jobs_worker_completed_at", "jobs", ["worker_id", "completed_at"]
    )

    op.add_column(
        "point_entries",
        sa.Column(
            "kind",
            sa.Text(),
            server_default=sa.text("'earned'"),
            nullable=False,
        ),
    )
    op.drop_constraint(
        "uq_point_entries_job_points", "point_entries", type_="unique"
    )
    op.create_check_constraint(
        "ck_point_entries_kind", "point_entries", f"kind IN {POINT_KINDS_SQL}"
    )
    op.create_check_constraint(
        "ck_point_entries_points_non_zero", "point_entries", "points <> 0"
    )
    op.create_unique_constraint(
        "uq_point_entries_job_kind", "point_entries", ["job_id", "kind"]
    )
    op.create_index("ix_point_entries_customer_id", "point_entries", ["customer_id"])

    op.add_column(
        "wallet_entries",
        sa.Column("topup_request_id", sa.BigInteger(), nullable=True),
    )
    op.create_foreign_key(
        "fk_wallet_entries_topup_request",
        "wallet_entries",
        "topup_requests",
        ["topup_request_id"],
        ["id"],
    )
    op.drop_constraint("ck_wallet_entries_kind", "wallet_entries", type_="check")
    op.create_check_constraint(
        "ck_wallet_entries_kind",
        "wallet_entries",
        f"kind IN {NEW_WALLET_KINDS_SQL}",
    )
    op.create_check_constraint(
        "ck_wallet_entries_topup_kind",
        "wallet_entries",
        "topup_request_id IS NULL OR kind = 'topup'",
    )
    op.create_unique_constraint(
        "uq_wallet_entries_topup_request", "wallet_entries", ["topup_request_id"]
    )
    op.create_index("ix_wallet_entries_worker_id", "wallet_entries", ["worker_id"])
    op.create_index(
        "uq_wallet_entries_free_credit_worker",
        "wallet_entries",
        ["worker_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'free_credit'"),
    )

    op.add_column(
        "topup_requests",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.add_column(
        "topup_requests",
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "topup_requests",
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_topup_requests_reviewed_by",
        "topup_requests",
        "users",
        ["reviewed_by"],
        ["id"],
    )
    op.execute(
        """
        UPDATE topup_requests
        SET transaction_ref = 'legacy-' || id
        WHERE transaction_ref IS NULL OR btrim(transaction_ref) = ''
        """
    )
    op.alter_column(
        "topup_requests", "transaction_ref", existing_type=sa.Text(), nullable=False
    )
    op.create_check_constraint(
        "ck_topup_requests_transaction_ref_nonempty",
        "topup_requests",
        "char_length(btrim(transaction_ref)) > 0",
    )
    op.create_index(
        "ix_topup_requests_worker_id", "topup_requests", ["worker_id"]
    )
    op.create_index("ix_topup_requests_status", "topup_requests", ["status"])


def downgrade() -> None:
    op.drop_index("ix_topup_requests_status", table_name="topup_requests")
    op.drop_index("ix_topup_requests_worker_id", table_name="topup_requests")
    op.drop_constraint(
        "ck_topup_requests_transaction_ref_nonempty",
        "topup_requests",
        type_="check",
    )
    op.alter_column(
        "topup_requests", "transaction_ref", existing_type=sa.Text(), nullable=True
    )
    op.drop_constraint(
        "fk_topup_requests_reviewed_by", "topup_requests", type_="foreignkey"
    )
    op.drop_column("topup_requests", "reviewed_by")
    op.drop_column("topup_requests", "reviewed_at")
    op.drop_column("topup_requests", "created_at")

    op.drop_index(
        "uq_wallet_entries_free_credit_worker", table_name="wallet_entries"
    )
    op.drop_index("ix_wallet_entries_worker_id", table_name="wallet_entries")
    op.drop_constraint(
        "uq_wallet_entries_topup_request", "wallet_entries", type_="unique"
    )
    op.drop_constraint(
        "ck_wallet_entries_topup_kind", "wallet_entries", type_="check"
    )
    op.drop_constraint("ck_wallet_entries_kind", "wallet_entries", type_="check")
    op.create_check_constraint(
        "ck_wallet_entries_kind",
        "wallet_entries",
        f"kind IN {OLD_WALLET_KINDS_SQL}",
    )
    op.drop_constraint(
        "fk_wallet_entries_topup_request", "wallet_entries", type_="foreignkey"
    )
    op.drop_column("wallet_entries", "topup_request_id")

    op.drop_index("ix_point_entries_customer_id", table_name="point_entries")
    op.drop_constraint(
        "uq_point_entries_job_kind", "point_entries", type_="unique"
    )
    op.drop_constraint(
        "ck_point_entries_points_non_zero", "point_entries", type_="check"
    )
    op.drop_constraint("ck_point_entries_kind", "point_entries", type_="check")
    op.drop_column("point_entries", "kind")
    op.create_unique_constraint(
        "uq_point_entries_job_points", "point_entries", ["job_id", "points"]
    )

    op.drop_index("ix_jobs_worker_completed_at", table_name="jobs")
    op.drop_constraint(
        "ck_jobs_reward_points_non_negative", "jobs", type_="check"
    )
    op.drop_constraint("ck_jobs_commission_non_negative", "jobs", type_="check")
    op.drop_constraint("ck_jobs_discount_within_fee", "jobs", type_="check")
    op.drop_column("jobs", "completed_at")
    op.drop_column("jobs", "reward_points_used")

    op.drop_table("worker_billing_overrides")
    op.drop_table("platform_settings")
