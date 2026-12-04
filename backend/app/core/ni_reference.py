"""National Insurance reference data: thresholds and category rates by pay date (SNOV-377).

Class 1 contributions depend on two things: the thresholds, which are the same
for everyone but change each tax year, and the category rates, which depend on
the employee's category letter and on which band the earnings fall in. Both are
effective-dated rows, like the PAYE reference data, so a historical run resolves
the figures that applied on its own pay date.

This module holds the lookup and consistency rules as pure functions over plain
rows. The national-insurance repository stores the rows in the same shape as
``docs/handbook/ni-reference-data.csv`` and ``ni-category-rates.csv``.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

#: The Class 1 categories. Must match the framework catalogue in
#: ``app.core.payroll_framework.NI_CATEGORIES``; a test checks this.
CATEGORIES: tuple[str, ...] = (
    "A", "B", "C", "D", "E", "F", "H", "I", "J", "K", "L", "M", "N", "S", "V", "Z",
)

#: Categories whose employer NI is nil up to an upper secondary threshold.
UPPER_SECONDARY_CODES: tuple[str, ...] = ("UST_UNDER21", "UST_APPRENTICE", "UST_VETERAN", "FIUST")

PERIODS: tuple[str, ...] = ("weekly", "monthly", "annual")


class NiReferenceError(ValueError):
    """Base class for NI reference lookup and consistency failures."""


class NiThresholdNotFoundError(NiReferenceError):
    """No threshold row covers the code, period and date."""


class NiRateNotFoundError(NiReferenceError):
    """No category rate row covers the category and date."""


@dataclass(frozen=True)
class ThresholdRow:
    code: str
    period: str
    value: Decimal
    valid_from: date
    valid_to: date | None

    def covers(self, on: date) -> bool:
        if on < self.valid_from:
            return False
        return self.valid_to is None or on <= self.valid_to


@dataclass(frozen=True)
class CategoryRateRow:
    category: str
    employee_rate_pt_to_uel: Decimal
    employee_rate_above_uel: Decimal
    employer_rate_st_to_ust: Decimal
    employer_rate_above_ust: Decimal
    upper_secondary_threshold_code: str | None
    valid_from: date
    valid_to: date | None

    def covers(self, on: date) -> bool:
        if on < self.valid_from:
            return False
        return self.valid_to is None or on <= self.valid_to


def load_thresholds(rows: Iterable[Mapping[str, str]]) -> list[ThresholdRow]:
    """Build threshold rows from CSV-style mappings, validating each one."""
    loaded = []
    for row in rows:
        period = row["period"]
        if period not in PERIODS:
            raise NiReferenceError(f"period must be one of {PERIODS}, got {period!r}")
        valid_to = row.get("valid_to") or None
        loaded.append(
            ThresholdRow(
                code=row["code"],
                period=period,
                value=Decimal(row["value"]),
                valid_from=date.fromisoformat(row["valid_from"]),
                valid_to=date.fromisoformat(valid_to) if valid_to else None,
            )
        )
    return loaded


def load_category_rates(rows: Iterable[Mapping[str, str]]) -> list[CategoryRateRow]:
    """Build category rate rows from CSV-style mappings, validating each one."""
    loaded = []
    for row in rows:
        category = row["category"]
        if category not in CATEGORIES:
            raise NiReferenceError(f"unknown NI category {category!r}")
        ust = row.get("upper_secondary_threshold_code") or None
        if ust is not None and ust not in UPPER_SECONDARY_CODES:
            raise NiReferenceError(f"unknown upper secondary threshold {ust!r}")
        valid_to = row.get("valid_to") or None
        loaded.append(
            CategoryRateRow(
                category=category,
                employee_rate_pt_to_uel=Decimal(row["employee_rate_pt_to_uel_pct"]),
                employee_rate_above_uel=Decimal(row["employee_rate_above_uel_pct"]),
                employer_rate_st_to_ust=Decimal(row["employer_rate_st_to_ust_pct"]),
                employer_rate_above_ust=Decimal(row["employer_rate_above_ust_pct"]),
                upper_secondary_threshold_code=ust,
                valid_from=date.fromisoformat(row["valid_from"]),
                valid_to=date.fromisoformat(valid_to) if valid_to else None,
            )
        )
    return loaded


def threshold_in_force(
    thresholds: Iterable[ThresholdRow],
    code: str,
    period: str,
    on: date,
) -> ThresholdRow:
    """The threshold for a code and period on a pay date. Never a default."""
    matches = [
        t for t in thresholds if t.code == code and t.period == period and t.covers(on)
    ]
    if not matches:
        raise NiThresholdNotFoundError(f"no {code} ({period}) threshold on {on.isoformat()}")
    if len(matches) > 1:
        raise NiReferenceError(f"{len(matches)} {code} ({period}) rows cover {on.isoformat()}")
    return matches[0]


def rate_in_force(
    rates: Iterable[CategoryRateRow],
    category: str,
    on: date,
) -> CategoryRateRow:
    """The category's rate row on a pay date."""
    matches = [r for r in rates if r.category == category and r.covers(on)]
    if not matches:
        raise NiRateNotFoundError(f"no category {category} rate on {on.isoformat()}")
    if len(matches) > 1:
        raise NiReferenceError(f"{len(matches)} category {category} rows cover {on.isoformat()}")
    return matches[0]


def check_threshold_order(thresholds: Iterable[ThresholdRow], on: date) -> list[str]:
    """Return a list of ordering problems for the thresholds in force on a date.

    The bands must run ST < LEL < PT < UEL, and every upper secondary threshold
    must be at least the secondary threshold. An empty list means the set is
    consistent.
    """
    rows = [t for t in thresholds if t.covers(on)]
    problems: list[str] = []
    for period in PERIODS:
        values = {t.code: t.value for t in rows if t.period == period}
        required = ("ST", "LEL", "PT", "UEL")
        if not all(code in values for code in required):
            problems.append(f"{period}: missing one of {', '.join(required)}")
            continue
        if not (values["ST"] < values["LEL"] < values["PT"] < values["UEL"]):
            problems.append(f"{period}: ST < LEL < PT < UEL does not hold")
        for code in UPPER_SECONDARY_CODES:
            if code in values and values[code] < values["ST"]:
                problems.append(f"{period}: {code} is below ST")
    return problems
