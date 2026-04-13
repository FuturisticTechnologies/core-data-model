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
