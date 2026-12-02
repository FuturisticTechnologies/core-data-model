"""Effective-dated statutory payment reference data (SSP, SMP, SPP).

Revision ID: 20261202_0003
Revises: 20260501_0002
Create Date: 2026-12-02

SNOV-442. Rates and thresholds live in data, not in calculation code. The seed
rows below are a frozen copy of ``SEED_ROWS`` in
``app/core/statutory_reference.py``; tests keep the two identical. Do not edit
this revision after it reaches main: add a new revision instead.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261202_0003"
down_revision: str | None = "20260501_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GOV_SSP_URL = "https://www.gov.uk/statutory-sick-pay"
GOV_SMP_URL = "https://www.gov.uk/maternity-pay-leave/pay"
GOV_SPP_URL = "https://www.gov.uk/statutory-paternity-pay-leave"
GOV_RATES_2025_26_URL = "https://www.gov.uk/guidance/rates-and-thresholds-for-employers-2025-to-2026"

TABLE = "statutory_reference_values"

SEED = [
    # 2025/26
    ("2025/26", "SSP_WEEKLY_RATE", "SSP weekly flat rate", "118.75", "gbp_per_week",
     date(2025, 4, 6), date(2026, 4, 5), GOV_SSP_URL),
    ("2025/26", "SSP_EARNINGS_PERCENT", "SSP cap: share of average weekly earnings",
     "80", "percent", date(2025, 4, 6), date(2026, 4, 5), GOV_SSP_URL),
    ("2025/26", "SSP_WAITING_DAYS", "SSP waiting days before pay starts",
     "3", "days", date(2025, 4, 6), date(2026, 4, 5), GOV_SSP_URL),
    ("2025/26", "SSP_MAX_WEEKS", "SSP maximum entitlement",
     "28", "weeks", date(2025, 4, 6), date(2026, 4, 5), GOV_SSP_URL),
    ("2025/26", "SMP_PERCENT_RATE", "SMP first-period rate: share of AWE",
     "90", "percent", date(2025, 4, 6), date(2026, 4, 5), GOV_SMP_URL),
    ("2025/26", "SMP_PERCENT_WEEKS", "SMP first-period length",
     "6", "weeks", date(2025, 4, 6), date(2026, 4, 5), GOV_SMP_URL),
    ("2025/26", "SMP_FLAT_RATE", "SMP statutory flat rate (second period)",
     "187.18", "gbp_per_week", date(2025, 4, 6), date(2026, 4, 4), GOV_SMP_URL),
    ("2025/26", "SMP_FLAT_WEEKS", "SMP flat-rate period length",
     "33", "weeks", date(2025, 4, 6), date(2026, 4, 5), GOV_SMP_URL),
    ("2025/26", "SPP_FLAT_RATE", "SPP statutory flat rate",
     "187.18", "gbp_per_week", date(2025, 4, 6), date(2026, 4, 5), GOV_SPP_URL),
    ("2025/26", "SPP_MAX_WEEKS", "SPP maximum entitlement",
     "2", "weeks", date(2025, 4, 6), date(2026, 4, 5), GOV_SPP_URL),
    ("2025/26", "SPP_WINDOW_WEEKS", "SPP permitted window after birth or placement",
     "52", "weeks", date(2025, 4, 6), date(2026, 4, 5), GOV_SPP_URL),
    ("2025/26", "LEL_WEEKLY", "Lower earnings limit (also the AWE threshold for SMP and SPP)",
     "125", "gbp_per_week", date(2025, 4, 6), date(2026, 4, 5), GOV_RATES_2025_26_URL),
    # 2026/27
    ("2026/27", "SSP_WEEKLY_RATE", "SSP weekly flat rate",
     "123.25", "gbp_per_week", date(2026, 4, 6), date(2027, 4, 5), GOV_SSP_URL),
    ("2026/27", "SSP_EARNINGS_PERCENT", "SSP cap: share of average weekly earnings",
     "80", "percent", date(2026, 4, 6), date(2027, 4, 5), GOV_SSP_URL),
    ("2026/27", "SSP_WAITING_DAYS", "SSP waiting days before pay starts (abolished 6 April 2026)",
     "0", "days", date(2026, 4, 6), date(2027, 4, 5), GOV_SSP_URL),
    ("2026/27", "SSP_MAX_WEEKS", "SSP maximum entitlement",
     "28", "weeks", date(2026, 4, 6), date(2027, 4, 5), GOV_SSP_URL),
    ("2026/27", "SMP_PERCENT_RATE", "SMP first-period rate: share of AWE",
     "90", "percent", date(2026, 4, 6), date(2027, 4, 5), GOV_SMP_URL),
    ("2026/27", "SMP_PERCENT_WEEKS", "SMP first-period length",
     "6", "weeks", date(2026, 4, 6), date(2027, 4, 5), GOV_SMP_URL),
    ("2026/27", "SMP_FLAT_RATE", "SMP statutory flat rate (second period)",
     "194.32", "gbp_per_week", date(2026, 4, 5), date(2027, 4, 5), GOV_SMP_URL),
    ("2026/27", "SMP_FLAT_WEEKS", "SMP flat-rate period length",
     "33", "weeks", date(2026, 4, 6), date(2027, 4, 5), GOV_SMP_URL),
    ("2026/27", "SPP_FLAT_RATE", "SPP statutory flat rate",
     "194.32", "gbp_per_week", date(2026, 4, 6), date(2027, 4, 5), GOV_SPP_URL),
    ("2026/27", "SPP_MAX_WEEKS", "SPP maximum entitlement",
     "2", "weeks", date(2026, 4, 6), date(2027, 4, 5), GOV_SPP_URL),
    ("2026/27", "SPP_WINDOW_WEEKS", "SPP permitted window after birth or placement",
     "52", "weeks", date(2026, 4, 6), date(2027, 4, 5), GOV_SPP_URL),
    # 2026/27 LEL is deliberately not seeded until the published figure is confirmed.
]


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            primary_key=True,
        ),
        sa.Column("tax_year", sa.String(length=7), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("value", sa.Numeric(14, 2), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("source_url", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "code",
            "effective_from",
            name="uq_statutory_reference_values_code_effective_from",
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_statutory_reference_values_dates_ordered",
        ),
        sa.CheckConstraint("value >= 0", name="ck_statutory_reference_values_non_negative"),
        sa.CheckConstraint(
            "unit IN ('gbp_per_week', 'percent', 'weeks', 'days')",
            name="ck_statutory_reference_values_unit",
        ),
    )
    op.create_index("ix_statutory_reference_values_code", TABLE, ["code"])

    # Two rows for the same code may never cover the same day. This is what
    # makes "the value in force on date X" a single, unambiguous answer.
    op.execute(
        f"""
        ALTER TABLE {TABLE}
        ADD CONSTRAINT ex_statutory_reference_values_no_overlap
        EXCLUDE USING gist (
            code WITH =,
            daterange(effective_from, COALESCE(effective_to, 'infinity'::date), '[]') WITH &&
        )
        """
    )

    table = sa.table(
        TABLE,
        sa.column("tax_year", sa.String),
        sa.column("code", sa.String),
        sa.column("description", sa.String),
        sa.column("value", sa.Numeric(14, 2)),
        sa.column("unit", sa.String),
        sa.column("effective_from", sa.Date),
        sa.column("effective_to", sa.Date),
        sa.column("source_url", sa.String),
    )
    op.bulk_insert(
        table,
        [
            {
                "tax_year": tax_year,
                "code": code,
                "description": description,
                "value": Decimal(value),
                "unit": unit,
                "effective_from": effective_from,
                "effective_to": effective_to,
                "source_url": source_url,
            }
            for (
                tax_year,
                code,
                description,
                value,
                unit,
                effective_from,
                effective_to,
                source_url,
            ) in SEED
        ],
    )


def downgrade() -> None:
    op.execute(
        f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS ex_statutory_reference_values_no_overlap"
    )
    op.drop_index("ix_statutory_reference_values_code", table_name=TABLE)
    op.drop_table(TABLE)
