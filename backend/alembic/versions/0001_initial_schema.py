"""Initialize all 7 core PingVault tables and composite indexes.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-03 16:20:00

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. subscriptions
    op.create_table(
        "subscriptions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("icon_code", sa.String(length=16), nullable=False, server_default="SR"),
        sa.Column("category", sa.String(length=32), nullable=False, server_default="其他"),
        sa.Column("amount", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="CNY"),
        sa.Column("billing_cycle", sa.String(length=16), nullable=False, server_default="monthly"),
        sa.Column("next_billing_date", sa.Date(), nullable=False),
        sa.Column("is_trial", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("cancel_guide", sa.Text(), nullable=True),
        sa.Column("cancel_url", sa.String(length=512), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("template_key", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_subscriptions_status_next_date",
        "subscriptions",
        ["status", "next_billing_date"],
        unique=False,
    )
    op.create_index(
        "ix_subscriptions_category",
        "subscriptions",
        ["category"],
        unique=False,
    )

    # 2. pending_items
    op.create_table(
        "pending_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("confidence", sa.Integer(), nullable=False, server_default="85"),
        sa.Column("service_name", sa.String(length=100), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False, server_default="其他"),
        sa.Column("amount", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="CNY"),
        sa.Column("billing_cycle", sa.String(length=16), nullable=False, server_default="monthly"),
        sa.Column("next_billing_date", sa.Date(), nullable=True),
        sa.Column("is_trial", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("raw_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_duplicate", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("matched_subscription_id", sa.Integer(), nullable=True),
        sa.Column("original_amount", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["matched_subscription_id"],
            ["subscriptions.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_pending_items_status_created",
        "pending_items",
        ["status", sa.text("created_at DESC")],
        unique=False,
    )

    # 3. probes
    op.create_table(
        "probes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("probe_type", sa.String(length=24), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("target", sa.String(length=512), nullable=True),
        sa.Column("encrypted_secret", sa.Text(), nullable=True),
        sa.Column("secret_mask", sa.String(length=64), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="CNY"),
        sa.Column("balance_type", sa.String(length=16), nullable=False),
        sa.Column("threshold_value", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("monthly_budget", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("hourly_spike_limit", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("spike_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("check_interval_min", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("last_status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("last_value", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("meta_json", sa.Text(), nullable=True, server_default="{}"),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_probes_mode_status",
        "probes",
        ["mode", "last_status"],
        unique=False,
    )
    op.create_index(
        "ix_probes_enabled_checked",
        "probes",
        ["is_enabled", "last_checked_at"],
        unique=False,
    )

    # 4. probe_history
    op.create_table(
        "probe_history",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("probe_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("value", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("delta_cost", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("is_recharged", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["probe_id"], ["probes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_probe_history_probe_id_checked_at",
        "probe_history",
        ["probe_id", sa.text("checked_at DESC")],
        unique=False,
    )

    # 5. notification_channels
    op.create_table(
        "notification_channels",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("channel_type", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("encrypted_config", sa.Text(), nullable=False),
        sa.Column("config_mask", sa.String(length=128), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    # 6. alert_logs
    op.create_table(
        "alert_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("event_key", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("level", sa.String(length=16), nullable=False, server_default="warning"),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("channel_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="sent"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["channel_id"],
            ["notification_channels.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_alert_logs_event_key_sent_at",
        "alert_logs",
        ["event_key", sa.text("sent_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_alert_logs_channel_event_sent",
        "alert_logs",
        ["channel_id", "event_key", "status", sa.text("sent_at DESC")],
        unique=False,
    )

    # 7. app_settings
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_encrypted", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
    op.drop_index("ix_alert_logs_channel_event_sent", table_name="alert_logs")
    op.drop_index("ix_alert_logs_event_key_sent_at", table_name="alert_logs")
    op.drop_table("alert_logs")
    op.drop_table("notification_channels")
    op.drop_index("ix_probe_history_probe_id_checked_at", table_name="probe_history")
    op.drop_table("probe_history")
    op.drop_index("ix_probes_enabled_checked", table_name="probes")
    op.drop_index("ix_probes_mode_status", table_name="probes")
    op.drop_table("probes")
    op.drop_index("ix_pending_items_status_created", table_name="pending_items")
    op.drop_table("pending_items")
    op.drop_index("ix_subscriptions_category", table_name="subscriptions")
    op.drop_index("ix_subscriptions_status_next_date", table_name="subscriptions")
    op.drop_table("subscriptions")
