"""Statutory recovery and compensation rates for SSP, SMP and SPP (SNOV-443).

When an employer pays Statutory Maternity Pay (SMP) or Statutory Paternity Pay
(SPP), part of it can be recovered from HMRC through the Employer Payment Summary
(EPS), and a small employer can claim a further compensation amount on the same
payments. Statutory Sick Pay (SSP) is not recoverable, so it is reported as paid
with zero recovery.

Rates are never hard-coded inside a calculation. Each rate is a row in
``RECOVERY_RATE_ROWS`` with an effective window, and the calculation asks for the
row in force on the payment's period date:

    rate = recovery_rate_in_force("SMP_RECOVERY_PERCENT", period_date)

so a historic pay run is recalculated on the rate that applied then, and each
drill-through line can cite the code, percentage and window it used. A missing
rate raises ``MissingRecoveryRateError`` rather than falling back to a default.

Every amount is a ``Decimal`` at two places. Floats are refused, and a money value
with more than two decimal places is refused rather than rounded silently.

.. note::
   The percentages below (92% recovery, 3% compensation) are the published HMRC
   rules as understood at the time of writing. They must be checked against the
   HMRC source before a report is released to EPS. Only the rows for 2025/26 and
   2026/27 are seeded; any other period fails loudly.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

PENNY = Decimal("0.01")
ZERO = Decimal("0.00")
HUNDRED = Decimal(100)

GOV_SMP_URL = "https://www.gov.uk/maternity-pay-leave/pay"
GOV_SPP_URL = "https://www.gov.uk/statutory-paternity-pay-leave"
GOV_SSP_URL = "https://www.gov.uk/statutory-sick-pay"


class Scheme(StrEnum):
    """The statutory payment schemes covered by the report."""

    SSP = "SSP"
    SMP = "SMP"
    SPP = "SPP"


#: Schemes whose payments can be recovered from HMRC through EPS.
RECOVERABLE_SCHEMES: frozenset[Scheme] = frozenset({Scheme.SMP, Scheme.SPP})


class StatutoryRecoveryError(ValueError):
    """A money value or statutory input is not valid for the recovery calculation."""


class MissingRecoveryRateError(LookupError):
    """No recovery or compensation rate covers the requested code and date."""


@dataclass(frozen=True)
class RecoveryRate:
    """One effective-dated recovery or compensation percentage."""

    code: str
    scheme: Scheme
    description: str
    percent: Decimal
    tax_year: str
    effective_from: date
    effective_to: date
    source_url: str


def _rate(
    code: str,
    scheme: Scheme,
    description: str,
    percent: str,
    tax_year: str,
    effective_from: date,
    effective_to: date,
    source_url: str,
) -> RecoveryRate:
    return RecoveryRate(
        code=code,
        scheme=scheme,
        description=description,
        percent=Decimal(percent),
        tax_year=tax_year,
        effective_from=effective_from,
        effective_to=effective_to,
        source_url=source_url,
    )


_Y2526 = "2025/26"
_Y2627 = "2026/27"
_Y2526_WINDOW = (date(2025, 4, 6), date(2026, 4, 5))
_Y2627_WINDOW = (date(2026, 4, 6), date(2027, 4, 5))

#: The canonical recovery and compensation rows. Two per recoverable scheme,
#: seeded for each tax year covered by SNOV-442.
RECOVERY_RATE_ROWS: tuple[RecoveryRate, ...] = (
    # --- 2025/26 ---------------------------------------------------------------
    _rate(
        "SMP_RECOVERY_PERCENT",
        Scheme.SMP,
        "SMP recoverable share of SMP paid",
        "92",
        _Y2526,
        *_Y2526_WINDOW,
        GOV_SMP_URL,
    ),
    _rate(
        "SMP_COMPENSATION_PERCENT",
        Scheme.SMP,
        "SMP compensation for small employers, share of SMP paid",
        "3",
        _Y2526,
        *_Y2526_WINDOW,
        GOV_SMP_URL,
    ),
    _rate(
        "SPP_RECOVERY_PERCENT",
        Scheme.SPP,
        "SPP recoverable share of SPP paid",
        "92",
        _Y2526,
        *_Y2526_WINDOW,
        GOV_SPP_URL,
    ),
    _rate(
        "SPP_COMPENSATION_PERCENT",
        Scheme.SPP,
        "SPP compensation for small employers, share of SPP paid",
        "3",
        _Y2526,
        *_Y2526_WINDOW,
        GOV_SPP_URL,
    ),
    # --- 2026/27 ---------------------------------------------------------------
    _rate(
        "SMP_RECOVERY_PERCENT",
        Scheme.SMP,
        "SMP recoverable share of SMP paid",
        "92",
        _Y2627,
        *_Y2627_WINDOW,
        GOV_SMP_URL,
    ),
    _rate(
        "SMP_COMPENSATION_PERCENT",
        Scheme.SMP,
        "SMP compensation for small employers, share of SMP paid",
        "3",
        _Y2627,
        *_Y2627_WINDOW,
        GOV_SMP_URL,
    ),
    _rate(
        "SPP_RECOVERY_PERCENT",
        Scheme.SPP,
        "SPP recoverable share of SPP paid",
        "92",
        _Y2627,
        *_Y2627_WINDOW,
        GOV_SPP_URL,
    ),
    _rate(
        "SPP_COMPENSATION_PERCENT",
        Scheme.SPP,
        "SPP compensation for small employers, share of SPP paid",
        "3",
        _Y2627,
        *_Y2627_WINDOW,
        GOV_SPP_URL,
    ),
)


def require_money(value: Any, *, field: str = "amount") -> Decimal:
    """Return ``value`` as a two-place Decimal, or raise.

    Refuses floats (binary noise breaks the penny tie-out), non-numeric input,
    non-finite values, and values with more than two decimal places.
    """
    if isinstance(value, float):
        raise StatutoryRecoveryError(f"{field} must not be a float: {value!r}")
    if value is None or isinstance(value, bool):
        raise StatutoryRecoveryError(f"{field} is not a money amount: {value!r}")
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise StatutoryRecoveryError(f"{field} is not a money amount: {value!r}") from exc
    if not amount.is_finite():
        raise StatutoryRecoveryError(f"{field} is not finite: {value!r}")
    if amount != amount.quantize(PENNY):
        raise StatutoryRecoveryError(f"{field} has more than two decimal places: {value!r}")
    return amount.quantize(PENNY)


def percent_of(amount: Decimal, percent: Decimal) -> Decimal:
    """``amount`` times ``percent``/100, rounded to the penny, half up."""
    return (amount * percent / HUNDRED).quantize(PENNY, rounding=ROUND_HALF_UP)


def rate_in_force(code: str, on: date) -> RecoveryRate:
    """The single rate with ``code`` in force on ``on``.

    Raises ``MissingRecoveryRateError`` if no seeded row covers that date.
    """
    for row in RECOVERY_RATE_ROWS:
        if row.code == code and row.effective_from <= on <= row.effective_to:
            return row
    raise MissingRecoveryRateError(f"no {code} rate in force on {on}")


@dataclass(frozen=True)
class LineRecovery:
    """The recovery and compensation for one statutory payment, with its rates."""

    recoverable: Decimal
    compensation: Decimal
    recovery_rate: RecoveryRate | None
    compensation_rate: RecoveryRate | None

    @property
    def claimable(self) -> Decimal:
        return self.recoverable + self.compensation


def line_recovery(
    scheme: Scheme,
    amount: Decimal,
    period_date: date,
    *,
    small_employer: bool,
) -> LineRecovery:
    """Recovery and compensation for one payment of ``amount`` under ``scheme``.

    * SSP is not recoverable, so both amounts are zero and no rate is cited.
    * SMP and SPP recover the recovery percentage of the amount.
    * Compensation applies to SMP and SPP only, and only when the employer is a
      small employer for the run. No compensation rate is looked up otherwise.
    """
    amount = require_money(amount)
    if scheme not in RECOVERABLE_SCHEMES:
        return LineRecovery(ZERO, ZERO, None, None)

    recovery_rate = rate_in_force(f"{scheme}_RECOVERY_PERCENT", period_date)
    recoverable = percent_of(amount, recovery_rate.percent)

    if not small_employer:
        return LineRecovery(recoverable, ZERO, recovery_rate, None)

    compensation_rate = rate_in_force(f"{scheme}_COMPENSATION_PERCENT", period_date)
    compensation = percent_of(amount, compensation_rate.percent)
    return LineRecovery(recoverable, compensation, recovery_rate, compensation_rate)


def sum_money(values: Iterable[Decimal]) -> Decimal:
    """Sum money values, keeping the two-place scale."""
    total = ZERO
    for value in values:
        total += require_money(value)
    return total.quantize(PENNY)
