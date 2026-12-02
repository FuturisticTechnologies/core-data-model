"""Effective-dated statutory payment reference data for SSP, SMP and SPP (SNOV-442).

Calculations never hold a statutory rate or threshold of their own. They ask
this module for the value in force on the date of the pay period being run:

    value = await value_in_force(session, "SSP_WEEKLY_RATE", period_date)

so a run for a prior period uses the rate that applied at the time. A missing
value raises ``MissingStatutoryReferenceError`` rather than falling back to a
default, because a silent default is an underpayment nobody notices.

``SEED_ROWS`` is the canonical 2025/26 and 2026/27 dataset. The migration
``20261202_0003`` carries its own copy for Postgres (migrations must not import
application code), and a test keeps the two in step.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.statutory import StatutoryReferenceValue

GOV_SSP_URL = "https://www.gov.uk/statutory-sick-pay"
GOV_SMP_URL = "https://www.gov.uk/maternity-pay-leave/pay"
GOV_SPP_URL = "https://www.gov.uk/statutory-paternity-pay-leave"
GOV_RATES_2025_26_URL = "https://www.gov.uk/guidance/rates-and-thresholds-for-employers-2025-to-2026"

#: UK tax year starts on 6 April. Changes that take effect on 5 April are
#: recorded with that date (see the SMP rows below).
TAX_YEAR_START_MONTH_DAY = (4, 6)


class MissingStatutoryReferenceError(LookupError):
    """No reference value covers the requested code and date."""


@dataclass(frozen=True)
class StatutoryValue:
    code: str
    value: Decimal
    unit: str
    tax_year: str
    effective_from: date
    effective_to: date | None


def tax_year_for(on: date) -> str:
    """Return the UK tax year containing ``on``, e.g. ``2026/27``."""
    start_year = on.year if (on.month, on.day) >= TAX_YEAR_START_MONTH_DAY else on.year - 1
    return f"{start_year}/{(start_year + 1) % 100:02d}"


def _row(
    tax_year: str,
    code: str,
    description: str,
    value: str,
    unit: str,
    effective_from: date,
    effective_to: date | None,
    source_url: str | None,
) -> dict[str, object]:
    return {
        "tax_year": tax_year,
        "code": code,
        "description": description,
        "value": Decimal(value),
        "unit": unit,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "source_url": source_url,
    }


_Y2526 = "2025/26"
_Y2627 = "2026/27"

SEED_ROWS: list[dict[str, object]] = [
    # --- 2025/26 (6 April 2025 to 5 April 2026) -------------------------------
    _row(_Y2526, "SSP_WEEKLY_RATE", "SSP weekly flat rate", "118.75", "gbp_per_week",
         date(2025, 4, 6), date(2026, 4, 5), GOV_SSP_URL),
    _row(_Y2526, "SSP_EARNINGS_PERCENT", "SSP cap: share of average weekly earnings",
         "80", "percent", date(2025, 4, 6), date(2026, 4, 5), GOV_SSP_URL),
    _row(_Y2526, "SSP_WAITING_DAYS", "SSP waiting days before pay starts",
         "3", "days", date(2025, 4, 6), date(2026, 4, 5), GOV_SSP_URL),
    _row(_Y2526, "SSP_MAX_WEEKS", "SSP maximum entitlement",
         "28", "weeks", date(2025, 4, 6), date(2026, 4, 5), GOV_SSP_URL),
    _row(_Y2526, "SMP_PERCENT_RATE", "SMP first-period rate: share of AWE",
         "90", "percent", date(2025, 4, 6), date(2026, 4, 5), GOV_SMP_URL),
    _row(_Y2526, "SMP_PERCENT_WEEKS", "SMP first-period length",
         "6", "weeks", date(2025, 4, 6), date(2026, 4, 5), GOV_SMP_URL),
    _row(_Y2526, "SMP_FLAT_RATE", "SMP statutory flat rate (second period)",
         "187.18", "gbp_per_week", date(2025, 4, 6), date(2026, 4, 4), GOV_SMP_URL),
    _row(_Y2526, "SMP_FLAT_WEEKS", "SMP flat-rate period length",
         "33", "weeks", date(2025, 4, 6), date(2026, 4, 5), GOV_SMP_URL),
    _row(_Y2526, "SPP_FLAT_RATE", "SPP statutory flat rate",
         "187.18", "gbp_per_week", date(2025, 4, 6), date(2026, 4, 5), GOV_SPP_URL),
    _row(_Y2526, "SPP_MAX_WEEKS", "SPP maximum entitlement",
         "2", "weeks", date(2025, 4, 6), date(2026, 4, 5), GOV_SPP_URL),
    _row(_Y2526, "SPP_WINDOW_WEEKS", "SPP permitted window after birth or placement",
         "52", "weeks", date(2025, 4, 6), date(2026, 4, 5), GOV_SPP_URL),
    _row(_Y2526, "LEL_WEEKLY", "Lower earnings limit (also the AWE threshold for SMP and SPP)",
         "125", "gbp_per_week", date(2025, 4, 6), date(2026, 4, 5), GOV_RATES_2025_26_URL),
    # --- 2026/27 (6 April 2026 to 5 April 2027) -------------------------------
    # SSP waiting days were abolished from 6 April 2026, so the value is 0.
    _row(_Y2627, "SSP_WEEKLY_RATE", "SSP weekly flat rate",
         "123.25", "gbp_per_week", date(2026, 4, 6), date(2027, 4, 5), GOV_SSP_URL),
    _row(_Y2627, "SSP_EARNINGS_PERCENT", "SSP cap: share of average weekly earnings",
         "80", "percent", date(2026, 4, 6), date(2027, 4, 5), GOV_SSP_URL),
    _row(_Y2627, "SSP_WAITING_DAYS", "SSP waiting days before pay starts (abolished 6 April 2026)",
         "0", "days", date(2026, 4, 6), date(2027, 4, 5), GOV_SSP_URL),
    _row(_Y2627, "SSP_MAX_WEEKS", "SSP maximum entitlement",
         "28", "weeks", date(2026, 4, 6), date(2027, 4, 5), GOV_SSP_URL),
    _row(_Y2627, "SMP_PERCENT_RATE", "SMP first-period rate: share of AWE",
         "90", "percent", date(2026, 4, 6), date(2027, 4, 5), GOV_SMP_URL),
    _row(_Y2627, "SMP_PERCENT_WEEKS", "SMP first-period length",
         "6", "weeks", date(2026, 4, 6), date(2027, 4, 5), GOV_SMP_URL),
    # Maternity rate rises on 5 April 2026; paternity and other family pay on 6 April.
    _row(_Y2627, "SMP_FLAT_RATE", "SMP statutory flat rate (second period)",
         "194.32", "gbp_per_week", date(2026, 4, 5), date(2027, 4, 5), GOV_SMP_URL),
    _row(_Y2627, "SMP_FLAT_WEEKS", "SMP flat-rate period length",
         "33", "weeks", date(2026, 4, 6), date(2027, 4, 5), GOV_SMP_URL),
    _row(_Y2627, "SPP_FLAT_RATE", "SPP statutory flat rate",
         "194.32", "gbp_per_week", date(2026, 4, 6), date(2027, 4, 5), GOV_SPP_URL),
    _row(_Y2627, "SPP_MAX_WEEKS", "SPP maximum entitlement",
         "2", "weeks", date(2026, 4, 6), date(2027, 4, 5), GOV_SPP_URL),
    _row(_Y2627, "SPP_WINDOW_WEEKS", "SPP permitted window after birth or placement",
         "52", "weeks", date(2026, 4, 6), date(2027, 4, 5), GOV_SPP_URL),
    # 2026/27 LEL is deliberately NOT seeded: the published figure has not been
    # confirmed. Seeding a guess would be worse than the lookup failing.
]


def _to_value(row: StatutoryReferenceValue) -> StatutoryValue:
    return StatutoryValue(
        code=row.code,
        # str() first: SQLite can hand back a float, and Decimal(float) keeps binary noise.
        value=Decimal(str(row.value)),
        unit=row.unit,
        tax_year=row.tax_year,
        effective_from=row.effective_from,
        effective_to=row.effective_to,
    )


async def values_in_force(session: AsyncSession, on: date) -> dict[str, StatutoryValue]:
    """Every reference value in force on ``on``, keyed by code."""
    stmt = select(StatutoryReferenceValue).where(
        StatutoryReferenceValue.effective_from <= on,
        or_(
            StatutoryReferenceValue.effective_to.is_(None),
            StatutoryReferenceValue.effective_to >= on,
        ),
    )
    result: dict[str, StatutoryValue] = {}
    for row in (await session.execute(stmt)).scalars():
        if row.code in result:
            # The database forbids overlapping rows per code; reaching this
            # means the reference data itself is corrupt, so fail loudly.
            raise RuntimeError(f"overlapping statutory reference rows for {row.code} on {on}")
        result[row.code] = _to_value(row)
    return result


async def value_in_force(session: AsyncSession, code: str, on: date) -> StatutoryValue:
    """The single value for ``code`` in force on ``on``.

    Raises ``MissingStatutoryReferenceError`` if no row covers that date.
    """
    stmt = select(StatutoryReferenceValue).where(
        StatutoryReferenceValue.code == code,
        StatutoryReferenceValue.effective_from <= on,
        or_(
            StatutoryReferenceValue.effective_to.is_(None),
            StatutoryReferenceValue.effective_to >= on,
        ),
    )
    row = (await session.execute(stmt)).scalars().first()
    if row is None:
        raise MissingStatutoryReferenceError(f"no {code} reference value in force on {on}")
    return _to_value(row)


async def seed_statutory_reference(session: AsyncSession) -> int:
    """Insert any ``SEED_ROWS`` not already present. Returns the number inserted.

    Used for local SQLite development. Postgres gets the same rows from the
    migration, so this is never needed there.
    """
    inserted = 0
    for data in SEED_ROWS:
        existing = await session.execute(
            select(StatutoryReferenceValue.id).where(
                StatutoryReferenceValue.code == data["code"],
                StatutoryReferenceValue.effective_from == data["effective_from"],
            )
        )
        if existing.first() is None:
            session.add(StatutoryReferenceValue(**data))
            inserted += 1
    if inserted:
        await session.flush()
    return inserted
