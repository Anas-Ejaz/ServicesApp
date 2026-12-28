"""Initial schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-27

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001_initial_schema"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JOB_STATUSES = (
    "requested",
    "accepted",
    "priced",
    "approved",
    "completed",
    "rejected",
    "cancelled",
    "expired",
    "under_review",
)
JOB_STATUSES_SQL = "(" + ",".join(f"'{s}'" for s in JOB_STATUSES) + ")"

WALLET_KINDS = ("free_credit", "topup", "commission", "refund", "reward_credit")
WALLET_KINDS_SQL = "(" + ",".join(f"'{k}'" for k in WALLET_KINDS) + ")"


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    op.create_table(
        "users",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("phone", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("blocked", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("phone", name="uq_users_phone"),
        sa.CheckConstraint("role IN ('customer','worker','admin')", name="ck_users_role"),
    )

    op.create_table(
        "services",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name_en", sa.Text(), nullable=False),
        sa.Column("name_ur", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name_en", name="uq_services_name_en"),
    )

    op.create_table(
        "workers",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=False),
        sa.Column("area", sa.Text(), nullable=False),
        sa.Column("lat", sa.Double(), nullable=False),
        sa.Column("lng", sa.Double(), nullable=False),
        sa.Column("inspection_fee", sa.Integer(), nullable=False),
        sa.Column("work_offered", sa.Text(), nullable=True),
        sa.Column("photo_path", sa.Text(), nullable=True),
        sa.Column("verified", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("available", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["service_id"], ["services.id"]),
        sa.PrimaryKeyConstraint("user_id"),
        sa.CheckConstraint(
            "inspection_fee >= 0", name="ck_workers_inspection_fee_non_negative"
        ),
    )
    op.create_index(
        "ix_workers_service_id_available_verified",
        "workers",
        ["service_id", "available", "verified"],
        unique=False,
    )

    op.create_table(
        "jobs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("worker_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            sa.Text(),
            server_default=sa.text("'requested'"),
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("lat", sa.Double(), nullable=True),
        sa.Column("lng", sa.Double(), nullable=True),
        sa.Column("inspection_fee", sa.Integer(), nullable=False),
        sa.Column("discount", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("commission", sa.Integer(), nullable=True),
        sa.Column("labour_price", sa.Integer(), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("customer_done", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("worker_done", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("worker_done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["customer_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["worker_id"], ["workers.user_id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(f"status IN {JOB_STATUSES_SQL}", name="ck_jobs_status"),
        sa.CheckConstraint("ends_at > starts_at", name="ck_jobs_ends_after_starts"),
    )

    op.create_table(
        "wallet_entries",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("worker_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["worker_id"], ["workers.user_id"]),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(f"kind IN {WALLET_KINDS_SQL}", name="ck_wallet_entries_kind"),
        sa.UniqueConstraint("job_id", "kind", name="uq_wallet_entries_job_kind"),
    )

    op.create_table(
        "topup_requests",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("worker_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("transaction_ref", sa.Text(), nullable=True),
        sa.Column("screenshot_path", sa.Text(), nullable=True),
        sa.Column(
            "status", sa.Text(), server_default=sa.text("'pending'"), nullable=False
        ),
        sa.ForeignKeyConstraint(["worker_id"], ["workers.user_id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("amount > 0", name="ck_topup_requests_amount_positive"),
        sa.CheckConstraint(
            "status IN ('pending','approved','rejected')", name="ck_topup_requests_status"
        ),
        sa.UniqueConstraint("transaction_ref", name="uq_topup_requests_transaction_ref"),
    )

    op.create_table(
        "point_entries",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_id", "points", name="uq_point_entries_job_points"),
    )

    op.create_table(
        "reviews",
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("hidden", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"]),
        sa.PrimaryKeyConstraint("job_id"),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="ck_reviews_rating_range"),
    )

    op.create_table(
        "device_tokens",
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("token"),
    )

    op.create_table(
        "worker_documents",
        sa.Column("worker_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cnic_encrypted", sa.Text(), nullable=False),
        sa.Column("cnic_front_path", sa.Text(), nullable=False),
        sa.Column("cnic_back_path", sa.Text(), nullable=False),
        sa.Column("consented_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["worker_id"], ["workers.user_id"]),
        sa.PrimaryKeyConstraint("worker_id"),
    )

    op.create_table(
        "job_photos",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_refresh_tokens_token_hash"),
    )

    op.create_table(
        "admin_actions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("admin_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["admin_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    # Inline `ends_at + INTERVAL '30 minutes'` is not IMMUTABLE in an index
    # expression, so it must live in an IMMUTABLE SQL function.
    op.execute(
        """
        CREATE FUNCTION busy_range(s TIMESTAMPTZ, e TIMESTAMPTZ) RETURNS tstzrange
          LANGUAGE sql IMMUTABLE
          AS $$ SELECT tstzrange(s, e + INTERVAL '30 minutes') $$;
        """
    )

    op.execute(
        """
        ALTER TABLE jobs ADD CONSTRAINT no_overlap EXCLUDE USING gist (
          worker_id WITH =,
          busy_range(starts_at, ends_at) WITH &&
        ) WHERE (status IN ('accepted','priced','approved') AND NOT worker_done);
        """
    )

    op.create_index(
        "ix_jobs_worker_ends_at_active",
        "jobs",
        ["worker_id", "ends_at"],
        unique=False,
        postgresql_where=sa.text("NOT worker_done"),
    )
    op.create_index("ix_jobs_customer_id", "jobs", ["customer_id"], unique=False)
    op.create_index("ix_jobs_worker_id", "jobs", ["worker_id"], unique=False)

    services_table = sa.table(
        "services",
        sa.column("name_en", sa.Text()),
        sa.column("name_ur", sa.Text()),
        sa.column("active", sa.Boolean()),
    )
    op.bulk_insert(
        services_table,
        [
            {"name_en": "electrician", "name_ur": "الیکٹریشن", "active": True},
            {"name_en": "plumber", "name_ur": "پلمبر", "active": True},
            {"name_en": "carpenter", "name_ur": "بڑھئی", "active": True},
            {"name_en": "painter", "name_ur": "پینٹر", "active": True},
        ],
    )


def downgrade() -> None:
    op.execute("ALTER TABLE jobs DROP CONSTRAINT IF EXISTS no_overlap")
    op.execute("DROP FUNCTION IF EXISTS busy_range(TIMESTAMPTZ, TIMESTAMPTZ)")

    op.drop_table("admin_actions")
    op.drop_table("refresh_tokens")
    op.drop_table("job_photos")
    op.drop_table("worker_documents")
    op.drop_table("device_tokens")
    op.drop_table("reviews")
    op.drop_table("point_entries")
    op.drop_table("topup_requests")
    op.drop_table("wallet_entries")
    op.drop_table("jobs")
    op.drop_table("workers")
    op.drop_table("services")
    op.drop_table("users")

    op.execute("DROP EXTENSION IF EXISTS btree_gist")
