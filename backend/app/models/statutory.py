"""Effective-dated statutory payment reference data (SNOV-442).

Global reference data, like the payroll framework catalog: there is no
``tenant_id``, because SSP, SMP and SPP rates are set by HMRC and DWP and are
the same for every employer.

Each row is one value (a weekly flat rate, a percentage, a waiting period, a
maximum entitlement) that was in force between ``effective_from`` and
``effective_to`` inclusive. ``effective_to`` is NULL for the open-ended current
row. A calculation picks the row that covers its pay period date, so a prior
period is always paid on the rates that applied at the time.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPkMixin

#: Units a reference value may carry. Enforced in the database as well as here.
STATUTORY_UNITS = ("gbp_per_week", "percent", "weeks", "days")


class StatutoryReferenceValue(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "statutory_reference_values"
    __table_args__ = (
        UniqueConstraint(
            "code",
            "effective_from",
            name="uq_statutory_reference_values_code_effective_from",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_statutory_reference_values_dates_ordered",
        ),
        CheckConstraint("value >= 0", name="ck_statutory_reference_values_non_negative"),
        CheckConstraint(
            "unit IN ('gbp_per_week', 'percent', 'weeks', 'days')",
            name="ck_statutory_reference_values_unit",
        ),
        Index("ix_statutory_reference_values_code", "code"),
    )

    #: Rate year the value is published for, e.g. ``2026/27``.
    tax_year: Mapped[str] = mapped_column(String(7), nullable=False)
    #: Stable machine code, e.g. ``SSP_WEEKLY_RATE``. Never reused for a new meaning.
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
