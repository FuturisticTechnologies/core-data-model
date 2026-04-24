"""Synthetic payroll dataset for performance and volume testing (SNOV-450).

Builds employers, workers, contracts, pay runs and payslips at a chosen scale so the
volume targets in the requirements (50,000 payslips an hour for one employer, many
employers for tenancy tests) can be evidenced without any real personal data.

* **Repeatable.** The same seed always gives the same dataset, byte for byte. Each
  employer has its own random stream, so adding employers never changes the ones
  already generated.
* **Synthetic only.** Names are numbered placeholders, National Insurance numbers use
  the ``QQ`` prefix that is never issued to a real person, and email addresses use the
  reserved ``.invalid`` domain. Nothing is drawn from a real source.
* **Covers the mix.** Every NI category, tax code type and pay frequency, directors and
  workers over State Pension age are all present once there are enough workers.

The payslip figures are illustrative, so that the rows add up. They are not payroll
results and must not be used to check the calculation engine.
"""
from __future__ import annotations

import hashlib
import random
from collections import Counter
from dataclasses import astuple, dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.core.ni_reference import CATEGORIES
from app.core.pay_run_ni_totals import money
from app.core.report_export import csv_bytes, fixed

#: Payslip batch target from the requirements: payslips an hour for one employer.
PAYSLIPS_PER_HOUR_TARGET = 50_000

#: Pay frequencies and how many periods each has in a tax year.
PAY_FREQUENCIES: dict[str, int] = {
    "weekly": 52,
    "fortnightly": 26,
    "four_weekly": 13,
    "monthly": 12,
}

#: Tax code types and example codes for each. Prefixes S and C are Scottish and Welsh.
TAX_CODE_TYPES: dict[str, tuple[str, ...]] = {
    "standard": ("1257L", "1100L", "1257M", "1257N"),
    "basic_rate": ("BR",),
    "higher_rate": ("D0",),
    "additional_rate": ("D1",),
    "zero_allowance": ("0T",),
    "no_tax": ("NT",),
    "k_code": ("K100", "K250"),
    "scottish": ("S1257L", "SBR"),
    "welsh": ("C1257L", "CBR"),
}

#: The first tax year of the data. Fixed, so output never depends on today's date.
TAX_YEAR_START = date(2026, 4, 6)

#: Age at which a worker is counted as over State Pension age. State Pension age is
#: between 66 and 67 for people working now, so 67 is over it on every schedule.
STATE_PENSION_AGE = 67

#: Fewest workers that can show every category, tax code type and pay frequency.
MINIMUM_WORKERS = max(len(CATEGORIES), len(TAX_CODE_TYPES), len(PAY_FREQUENCIES))

SYNTHETIC_EMAIL_DOMAIN = "synthetic.invalid"
SYNTHETIC_NI_PREFIX = "QQ"


class SyntheticDataError(ValueError):
    """Bad scale or seed for the synthetic dataset."""


@dataclass(frozen=True)
class Scale:
    """How big the dataset is: employers, workers per employer and pay runs per frequency."""

    name: str
    employers: int
    workers_per_employer: int
    pay_runs: int

    def __post_init__(self) -> None:
        for field in ("employers", "workers_per_employer", "pay_runs"):
            value = getattr(self, field)
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise SyntheticDataError(f"{field} must be a positive whole number: {value!r}")
        if self.workers < MINIMUM_WORKERS:
            raise SyntheticDataError(
                f"{self.workers} workers cannot show every category, tax code type and pay "
                f"frequency; at least {MINIMUM_WORKERS} are needed"
            )

    @property
    def workers(self) -> int:
        return self.employers * self.workers_per_employer

    @property
    def payslips(self) -> int:
        return self.workers * self.pay_runs

    def hours_at_target(self) -> Decimal:
        """Hours one employer's payslips take at the target rate (1 is the target met)."""
        return Decimal(self.workers_per_employer * self.pay_runs) / PAYSLIPS_PER_HOUR_TARGET


SCALES: dict[str, Scale] = {
    "smoke": Scale("smoke", employers=2, workers_per_employer=40, pay_runs=2),
    "tenancy": Scale("tenancy", employers=500, workers_per_employer=20, pay_runs=1),
    "volume": Scale(
        "volume", employers=1, workers_per_employer=PAYSLIPS_PER_HOUR_TARGET, pay_runs=1
    ),
}


@dataclass(frozen=True)
class Employer:
    employer_id: str
    name: str
    paye_reference: str


@dataclass(frozen=True)
class Worker:
    worker_id: str
    employer_id: str
    employee_number: str
    name: str
    email: str
    ni_number: str
    date_of_birth: date
    tax_code: str
    tax_code_type: str
    ni_category: str
    pay_frequency: str
    is_director: bool
    over_state_pension_age: bool


@dataclass(frozen=True)
class Contract:
    worker_id: str
    start_date: date
    annual_salary: Decimal
    hours_per_week: int


@dataclass(frozen=True)
class PayRun:
    run_id: str
    employer_id: str
    pay_frequency: str
    period_number: int
    period_start: date
    period_end: date
    payment_date: date


@dataclass(frozen=True)
class Payslip:
    payslip_id: str
    run_id: str
    worker_id: str
    gross_pay: Decimal
    tax: Decimal
    employee_ni: Decimal
    other_deductions: Decimal
    net_pay: Decimal
