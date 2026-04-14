"""Devolved income tax: Scottish and Welsh bands and tax code regions (SNOV-149).

Scotland sets its own income tax bands and rates for non-savings, non-dividend
income. Wales sets its rates too, at the same level as the rest of the UK for
2026/27. The region is read from the tax code prefix (``S`` or ``C``), never from
the worker's address, so one pay run can tax workers on UK-wide bands, Scottish
bands and Welsh bands side by side. National Insurance is not devolved and is
not touched here.

This module holds pure functions over plain values, so the rules can be checked
without a database. Band rows come from ``docs/handbook/devolved-income-tax-bands.csv``
and, for the rest of the UK, from the existing PAYE reference data. Money handling
is shared with ``app.core.pay_run_ni_totals``.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from app.core.pay_run_ni_totals import money
from app.core.report_export import csv_bytes, fixed

HUNDRED = Decimal(100)
ZERO = Decimal(0)


class DevolvedTaxError(ValueError):
    """Bad input to the devolved income tax rules."""


class BandNotFoundError(DevolvedTaxError):
    """No complete set of bands covers the region and date."""


class Region(StrEnum):
    """Where a tax code says the worker's income is taxed."""

    RUK = "RUK"
    SCOTLAND = "SCOTLAND"
    WALES = "WALES"


PREFIX_REGIONS: dict[str, Region] = {"": Region.RUK, "S": Region.SCOTLAND, "C": Region.WALES}

#: The band a flat code (BR, D0, D1...) taxes all pay at, by region.
FLAT_CODE_BANDS: dict[Region, dict[str, str]] = {
    Region.RUK: {"BR": "BASIC", "D0": "HIGHER", "D1": "ADDITIONAL"},
    Region.WALES: {"BR": "BASIC", "D0": "HIGHER", "D1": "ADDITIONAL"},
    Region.SCOTLAND: {
        "BR": "BASIC",
        "D0": "INTERMEDIATE",
        "D1": "HIGHER",
        "D2": "ADVANCED",
        "D3": "TOP",
    },
}

_CODE = re.compile(
    r"^(?P<prefix>[SC]?)(?P<body>BR|D[0-3]|NT|0T|K[0-9]{1,4}|[0-9]{1,4}[LMNTX]?)$"
)

KIND_ALLOWANCE = "allowance"
KIND_FLAT = "flat"
KIND_NO_TAX = "no_tax"


@dataclass(frozen=True)
class ParsedCode:
    """A tax code split into the region it names and how it taxes pay."""

    code: str
    region: Region
    kind: str
    allowance: Decimal = ZERO
    flat_band: str | None = None


def parse_tax_code(code: Any) -> ParsedCode:
    """Parse a tax code, upper-cased. Raises for anything that is not a valid code."""
    if not isinstance(code, str) or not code.strip():
        raise DevolvedTaxError("tax code must be a non-empty string")
    text = code.strip().upper()
    match = _CODE.match(text)
    if match is None:
        raise DevolvedTaxError(f"not a valid tax code: {code!r}")
    region = PREFIX_REGIONS[match["prefix"]]
    body = match["body"]
    if body == "NT":
        if match["prefix"]:
            raise DevolvedTaxError(f"NT has no regional prefix: {code!r}")
        return ParsedCode(text, region, KIND_NO_TAX)
    if body == "BR" or re.fullmatch(r"D[0-3]", body):
        band = FLAT_CODE_BANDS[region].get(body)
        if band is None:
            raise DevolvedTaxError(f"{body} is not a {region.value} tax code: {code!r}")
        return ParsedCode(text, region, KIND_FLAT, flat_band=band)
    if body.startswith("K"):
        return ParsedCode(text, region, KIND_ALLOWANCE, allowance=-Decimal(body[1:]) * 10)
    digits = re.match(r"[0-9]+", body)
    return ParsedCode(text, region, KIND_ALLOWANCE, allowance=Decimal(digits[0]) * 10)


def region_from_tax_code(code: Any) -> Region:
    """The region a tax code puts a worker in. The address plays no part."""
    return parse_tax_code(code).region


@dataclass(frozen=True)
class Band:
    """One income tax band. ``lower`` and ``upper`` are taxable income, after the allowance."""

    region: Region
    name: str
    rate_percent: Decimal
    lower: Decimal
    upper: Decimal | None
    valid_from: date
    valid_to: date | None

    def covers(self, on: date) -> bool:
        if on < self.valid_from:
            return False
        return self.valid_to is None or on <= self.valid_to


def _decimal(name: str, value: Any) -> Decimal:
    if isinstance(value, float):
        raise DevolvedTaxError(f"{name} must not be constructed from a float")
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except Exception as exc:
        raise DevolvedTaxError(f"{name} is not a number: {value!r}") from exc
    if not amount.is_finite():
        raise DevolvedTaxError(f"{name} is not finite: {value!r}")
    return amount


def _day(name: str, value: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise DevolvedTaxError(f"{name} is not an ISO date: {value!r}") from exc


def load_bands(rows: Iterable[Mapping[str, str]]) -> list[Band]:
    """Turn band rows (as read from the CSV) into bands, refusing a row that makes no sense."""
    bands: list[Band] = []
    for row in rows:
        try:
            region = Region(row["region"].strip().upper())
        except ValueError as exc:
            raise DevolvedTaxError(f"unknown region: {row['region']!r}") from exc
        name = row["band"].strip().upper()
        rate = _decimal(f"{region.value} {name} rate", row["rate_percent"])
        lower = _decimal(f"{region.value} {name} lower", row["from_amount"])
        upper = (
            _decimal(f"{region.value} {name} upper", row["to_amount"])
            if row["to_amount"].strip()
            else None
        )
        if not ZERO <= rate <= HUNDRED:
            raise DevolvedTaxError(f"{region.value} {name} rate must be 0 to 100: {rate}")
        if lower < ZERO or (upper is not None and upper <= lower):
            raise DevolvedTaxError(f"{region.value} {name} limits are not an increasing range")
        valid_to = _day("valid_to", row["valid_to"]) if row["valid_to"].strip() else None
        valid_from = _day("valid_from", row["valid_from"])
        if valid_to is not None and valid_to < valid_from:
            raise DevolvedTaxError(f"{region.value} {name} ends before it starts")
        bands.append(Band(region, name, rate, lower, upper, valid_from, valid_to))
    return bands


def bands_in_force(bands: Iterable[Band], region: Region, on: date) -> list[Band]:
    """The complete, ordered set of bands for a region on a pay date. Never a default.

    The set must start at zero, run without gaps or overlaps, and end open-ended,
    so that every pound of taxable income is in exactly one band.
    """
    chosen = sorted(
        (b for b in bands if b.region == region and b.covers(on)), key=lambda b: b.lower
    )
    if not chosen:
        raise BandNotFoundError(f"no {region.value} bands on {on.isoformat()}")
    expected = ZERO
    for band in chosen:
        if band.lower != expected:
            raise DevolvedTaxError(
                f"{region.value} bands have a gap or overlap at {expected} on {on.isoformat()}"
            )
        expected = band.upper if band.upper is not None else expected
        if band.upper is None and band is not chosen[-1]:
            raise DevolvedTaxError(f"{region.value} has a band above an open-ended band")
    if chosen[-1].upper is not None:
        raise DevolvedTaxError(f"{region.value} bands do not end with an open-ended band")
    return chosen


def uk_bands_from_paye_reference(rows: Iterable[Mapping[str, str]], on: date) -> list[Band]:
    """Build the UK-wide bands (England and Northern Ireland) from the PAYE reference rows.

    The PAYE reference stores the basic band width and the higher and additional
    thresholds as total income. The bands here are taxable income, so the personal
    allowance is taken off the additional threshold.
    """
    values: dict[str, Decimal] = {}
    window: tuple[date, date | None] | None = None
    for row in rows:
        start = _day("valid_from", row["valid_from"])
        end = _day("valid_to", row["valid_to"]) if row["valid_to"].strip() else None
        if start <= on and (end is None or on <= end):
            values[row["code"]] = _decimal(row["code"], row["value"])
            window = (start, end)
    needed = (
        "PERSONAL_ALLOWANCE", "BASIC_RATE_BAND", "BASIC_RATE", "HIGHER_RATE",
        "ADDITIONAL_RATE_THRESHOLD", "ADDITIONAL_RATE",
    )
    missing = [code for code in needed if code not in values]
    if missing or window is None:
        raise BandNotFoundError(f"PAYE reference has no {', '.join(missing)} on {on.isoformat()}")
    start, end = window
    basic_top = values["BASIC_RATE_BAND"]
    higher_top = values["ADDITIONAL_RATE_THRESHOLD"] - values["PERSONAL_ALLOWANCE"]
    return [
        Band(Region.RUK, "BASIC", values["BASIC_RATE"], ZERO, basic_top, start, end),
        Band(Region.RUK, "HIGHER", values["HIGHER_RATE"], basic_top, higher_top, start, end),
        Band(Region.RUK, "ADDITIONAL", values["ADDITIONAL_RATE"], higher_top, None, start, end),
    ]


def bands_by_region(
    band_rows: Iterable[Mapping[str, str]],
    paye_rows: Iterable[Mapping[str, str]],
    on: date,
) -> dict[Region, list[Band]]:
    """Every region's bands for a pay date: UK-wide from the PAYE rows, the rest from band rows."""
    devolved = load_bands(band_rows)
    result = {Region.RUK: uk_bands_from_paye_reference(paye_rows, on)}
    for region in (Region.SCOTLAND, Region.WALES):
        result[region] = bands_in_force(devolved, region, on)
    return result


def tax_on_taxable_income(taxable: Decimal, bands: Sequence[Band]) -> Decimal:
    """Tax on taxable income, band by band. Not rounded: callers round once."""
    if taxable <= ZERO:
        return ZERO
    tax = ZERO
    for band in bands:
        top = taxable if band.upper is None else min(taxable, band.upper)
        if top > band.lower:
            tax += (top - band.lower) * band.rate_percent / HUNDRED
    return tax


def annual_tax(annual_pay: Decimal, parsed: ParsedCode, bands: Sequence[Band]) -> Decimal:
    """Tax for a year of pay under a parsed tax code. Not rounded."""
    if parsed.kind == KIND_NO_TAX:
        return ZERO
    if parsed.kind == KIND_FLAT:
        band = next((b for b in bands if b.name == parsed.flat_band), None)
        if band is None:
            raise DevolvedTaxError(f"{parsed.code}: there is no {parsed.flat_band} band")
        return max(annual_pay, ZERO) * band.rate_percent / HUNDRED
    return tax_on_taxable_income(annual_pay - parsed.allowance, bands)


def period_tax(
    pay: Any,
    periods_per_year: int,
    parsed: ParsedCode,
    bands: Sequence[Band],
) -> Decimal:
    """Tax for one pay period: the pay is annualised, taxed, then divided back.

    This is the annualised method, which is exact for a worker paid the same each
    period. A worker on the cumulative basis needs the year to date as well, which
    this module does not model (see the handbook page, known gaps).
    """
    if not isinstance(periods_per_year, int) or isinstance(periods_per_year, bool):
        raise DevolvedTaxError("periods_per_year must be a whole number")
    if periods_per_year <= 0:
        raise DevolvedTaxError("periods_per_year must be positive")
    annual = money(pay) * periods_per_year
    return money(annual_tax(annual, parsed, bands) / periods_per_year)


@dataclass(frozen=True)
class WorkerPay:
    """One worker's taxable pay for the period, with the tax code in force."""

    employee_id: str
    tax_code: str
    pay: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.employee_id, str) or not self.employee_id.strip():
            raise DevolvedTaxError("employee_id must be a non-empty string")
        object.__setattr__(self, "pay", money(self.pay))


@dataclass(frozen=True)
class WorkerTax:
    employee_id: str
    tax_code: str
    region: Region
    pay: Decimal
    tax: Decimal


@dataclass(frozen=True)
class RunTax:
    pay_date: date
    periods_per_year: int
    lines: tuple[WorkerTax, ...]

    def total(self, region: Region | None = None) -> Decimal:
        return sum(
            (line.tax for line in self.lines if region is None or line.region == region), ZERO
        )

    def count(self, region: Region) -> int:
        return sum(1 for line in self.lines if line.region == region)


def run_income_tax(
    workers: Iterable[WorkerPay],
    pay_date: date,
    periods_per_year: int,
    bands: Mapping[Region, Sequence[Band]],
) -> RunTax:
    """Tax every worker in one pay run, each on the bands their tax code names.

    A worker on an S-prefixed code is taxed on Scottish bands, a C-prefixed code on
    Welsh bands and any other code on UK-wide bands, all in the same run. An
    employee listed twice, or a code that is not valid, stops the run: a wrong tax
    figure is worse than no figure.
    """
    lines: list[WorkerTax] = []
    seen: set[str] = set()
    for worker in workers:
        if worker.employee_id in seen:
            raise DevolvedTaxError(f"employee {worker.employee_id} appears twice in the run")
        seen.add(worker.employee_id)
        try:
            parsed = parse_tax_code(worker.tax_code)
        except DevolvedTaxError as exc:
            raise DevolvedTaxError(f"employee {worker.employee_id}: {exc}") from exc
        if parsed.region not in bands:
            raise BandNotFoundError(f"no {parsed.region.value} bands given for the run")
        tax = period_tax(worker.pay, periods_per_year, parsed, bands[parsed.region])
        lines.append(WorkerTax(worker.employee_id, parsed.code, parsed.region, worker.pay, tax))
    return RunTax(pay_date, periods_per_year, tuple(lines))


EXPORT_COLUMNS: tuple[str, ...] = (
    "pay_date",
    "employee_id",
    "tax_code",
    "region",
    "pay",
    "tax",
)


def run_rows(run: RunTax) -> list[dict[str, str]]:
    """One row per worker, in the order given, then one total row per region present."""
    rows = [
        {
            "pay_date": run.pay_date.isoformat(),
            "employee_id": line.employee_id,
            "tax_code": line.tax_code,
            "region": line.region.value,
            "pay": fixed(line.pay),
            "tax": fixed(line.tax),
        }
        for line in run.lines
    ]
    for region in Region:
        if run.count(region):
            rows.append(
                {
                    "pay_date": run.pay_date.isoformat(),
                    "employee_id": "",
                    "tax_code": "",
                    "region": f"{region.value} TOTAL",
                    "pay": fixed(sum((x.pay for x in run.lines if x.region == region), ZERO)),
                    "tax": fixed(run.total(region)),
                }
            )
    return rows


def export_csv(run: RunTax) -> bytes:
    """The run's tax by worker and region as the finance CSV (shared formatting)."""
    return csv_bytes(EXPORT_COLUMNS, run_rows(run))


__all__ = [
    "EXPORT_COLUMNS",
    "Band",
    "BandNotFoundError",
    "DevolvedTaxError",
    "ParsedCode",
    "Region",
    "RunTax",
    "WorkerPay",
    "WorkerTax",
    "annual_tax",
    "bands_by_region",
    "bands_in_force",
    "export_csv",
    "load_bands",
    "parse_tax_code",
    "period_tax",
    "region_from_tax_code",
    "run_income_tax",
    "run_rows",
    "tax_on_taxable_income",
    "uk_bands_from_paye_reference",
]
