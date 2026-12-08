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


#: Share of workers on each category when the category is not forced for coverage.
_CATEGORY_WEIGHTS: dict[str, int] = {
    "A": 80, "B": 1, "C": 4, "D": 1, "E": 1, "F": 1, "H": 3, "I": 1, "J": 3, "K": 1,
    "L": 1, "M": 3, "N": 1, "S": 1, "V": 1, "Z": 2,
}
_FREQUENCY_WEIGHTS = {"weekly": 20, "fortnightly": 10, "four_weekly": 5, "monthly": 65}
_TYPE_WEIGHTS = {
    "standard": 80, "basic_rate": 3, "higher_rate": 1, "additional_rate": 1,
    "zero_allowance": 4, "no_tax": 1, "k_code": 2, "scottish": 6, "welsh": 4,
}


def _forced_or_weighted(
    rng: random.Random, position: int, choices: tuple[str, ...], weights: dict[str, int]
) -> str:
    """The ``position``-th choice while there are some left to show, then a weighted pick.

    The forced picks are what guarantee coverage; the weighted picks make the rest
    look like a real workforce, mostly standard codes and category A.
    """
    if position < len(choices):
        return choices[position]
    return rng.choices(choices, [weights[c] for c in choices])[0]


def _birth_date(rng: random.Random, category: str) -> date:
    """A birth date whose age fits the category: C over pension age, M and H young."""
    if category == "C":
        age = rng.randint(STATE_PENSION_AGE, 80)
    elif category in ("M", "H"):
        age = rng.randint(16, 20)
    else:
        age = rng.randint(21, STATE_PENSION_AGE - 1)
    return date(TAX_YEAR_START.year - age, rng.randint(1, 12), rng.randint(1, 28))


def make_worker(
    rng: random.Random, seed: int, employer_id: str, index: int, global_index: int
) -> tuple[Worker, Contract]:
    """One worker and their contract. ``global_index`` is unique across the dataset."""
    category = _forced_or_weighted(rng, global_index, CATEGORIES, _CATEGORY_WEIGHTS)
    code_type = _forced_or_weighted(rng, global_index, tuple(TAX_CODE_TYPES), _TYPE_WEIGHTS)
    frequency = _forced_or_weighted(rng, global_index, tuple(PAY_FREQUENCIES), _FREQUENCY_WEIGHTS)
    is_director = index == 0 or rng.random() < 0.02
    number = f"{(global_index * 7919 + seed) % 10**6:06d}"
    suffix = "ABCD"[(global_index // 10**6) % 4]
    ordinal = global_index + 1
    worker = Worker(
        worker_id=f"W{ordinal:07d}",
        employer_id=employer_id,
        employee_number=f"E{index + 1:05d}",
        name=f"Synthetic Worker {ordinal:07d}",
        email=f"worker{ordinal:07d}@{SYNTHETIC_EMAIL_DOMAIN}",
        ni_number=f"{SYNTHETIC_NI_PREFIX}{number}{suffix}",
        date_of_birth=_birth_date(rng, category),
        tax_code=rng.choice(TAX_CODE_TYPES[code_type]),
        tax_code_type=code_type,
        ni_category=category,
        pay_frequency=frequency,
        is_director=is_director,
        over_state_pension_age=category == "C",
    )
    low, high = (60_000, 150_000) if is_director else (12_000, 90_000)
    contract = Contract(
        worker_id=worker.worker_id,
        start_date=TAX_YEAR_START - timedelta(days=rng.randint(30, 3650)),
        annual_salary=Decimal(rng.randrange(low, high, 500)).quantize(Decimal("0.01")),
        hours_per_week=rng.choice((16, 24, 37, 40)),
    )
    return worker, contract


def _period_dates(frequency: str, number: int) -> tuple[date, date]:
    """Start and end of the ``number``-th period (from zero) of a frequency in the tax year."""
    if frequency == "monthly":
        month = TAX_YEAR_START.month - 1 + number
        start = date(TAX_YEAR_START.year + month // 12, month % 12 + 1, TAX_YEAR_START.day)
        month += 1
        following = date(TAX_YEAR_START.year + month // 12, month % 12 + 1, TAX_YEAR_START.day)
        return start, following - timedelta(days=1)
    step = {"weekly": 7, "fortnightly": 14, "four_weekly": 28}[frequency]
    start = TAX_YEAR_START + timedelta(days=step * number)
    return start, start + timedelta(days=step - 1)


def make_pay_run(employer_id: str, frequency: str, number: int) -> PayRun:
    start, end = _period_dates(frequency, number)
    return PayRun(
        run_id=f"{employer_id}-{frequency}-{number + 1:02d}",
        employer_id=employer_id,
        pay_frequency=frequency,
        period_number=number + 1,
        period_start=start,
        period_end=end,
        payment_date=end,
    )


_ALLOWANCE = Decimal("12570")
_TAX_RATE = Decimal("0.20")
_NI_RATE = Decimal("0.08")
_PENSION_RATE = Decimal("0.05")


def make_payslip(run: PayRun, worker: Worker, contract: Contract, ordinal: int) -> Payslip:
    """An illustrative payslip whose figures add up: gross less tax, NI and other is net."""
    periods = PAY_FREQUENCIES[run.pay_frequency]
    gross = money(contract.annual_salary / periods)
    free_pay = money(_ALLOWANCE / periods)
    tax = money(max(gross - free_pay, Decimal(0)) * _TAX_RATE)
    ni = Decimal(0) if worker.ni_category == "C" else money(max(gross - free_pay, 0) * _NI_RATE)
    other = money(gross * _PENSION_RATE) if ordinal % 3 else money(0)
    return Payslip(
        payslip_id=f"{run.run_id}-{worker.worker_id}",
        run_id=run.run_id,
        worker_id=worker.worker_id,
        gross_pay=gross,
        tax=tax,
        employee_ni=money(ni),
        other_deductions=other,
        net_pay=money(gross - tax - ni - other),
    )


@dataclass(frozen=True)
class Dataset:
    seed: int
    scale: Scale
    employers: tuple[Employer, ...]
    workers: tuple[Worker, ...]
    contracts: tuple[Contract, ...]
    pay_runs: tuple[PayRun, ...]
    payslips: tuple[Payslip, ...]


def generate_dataset(scale: Scale, seed: int) -> Dataset:
    """Build the dataset for a scale and seed. The same inputs always give the same data."""
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise SyntheticDataError(f"seed must be a whole number: {seed!r}")
    employers: list[Employer] = []
    workers: list[Worker] = []
    contracts: list[Contract] = []
    runs: list[PayRun] = []
    payslips: list[Payslip] = []
    for number in range(scale.employers):
        rng = random.Random(f"{seed}/employer/{number}")
        employer_id = f"ER{number + 1:05d}"
        employers.append(
            Employer(employer_id, f"Synthetic Employer {number + 1:05d}", f"999/SY{number + 1:05d}")
        )
        staff: list[tuple[Worker, Contract]] = []
        for index in range(scale.workers_per_employer):
            global_index = number * scale.workers_per_employer + index
            staff.append(make_worker(rng, seed, employer_id, index, global_index))
        workers.extend(w for w, _ in staff)
        contracts.extend(c for _, c in staff)
        for frequency in PAY_FREQUENCIES:
            members = [(w, c) for w, c in staff if w.pay_frequency == frequency]
            if not members:
                continue
            for period in range(scale.pay_runs):
                run = make_pay_run(employer_id, frequency, period)
                runs.append(run)
                payslips.extend(
                    make_payslip(run, w, c, n) for n, (w, c) in enumerate(members)
                )
    return Dataset(
        seed,
        scale,
        tuple(employers),
        tuple(workers),
        tuple(contracts),
        tuple(runs),
        tuple(payslips),
    )


def dataset_fingerprint(dataset: Dataset) -> str:
    """SHA-256 over every record, in order. Equal fingerprints mean identical datasets."""
    digest = hashlib.sha256()
    for kind, records in (
        ("employer", dataset.employers),
        ("worker", dataset.workers),
        ("contract", dataset.contracts),
        ("pay_run", dataset.pay_runs),
        ("payslip", dataset.payslips),
    ):
        for record in records:
            line = kind + "|" + "|".join(str(value) for value in astuple(record))
            digest.update(line.encode("utf-8") + b"\n")
    return digest.hexdigest()


def coverage(dataset: Dataset) -> dict[str, dict[str, int]]:
    """How many workers fall in each category, tax code type and pay frequency."""
    return {
        "ni_category": dict(Counter(w.ni_category for w in dataset.workers)),
        "tax_code_type": dict(Counter(w.tax_code_type for w in dataset.workers)),
        "pay_frequency": dict(Counter(w.pay_frequency for w in dataset.workers)),
        "director": {"yes": sum(1 for w in dataset.workers if w.is_director)},
        "over_state_pension_age": {
            "yes": sum(1 for w in dataset.workers if w.over_state_pension_age)
        },
    }


def missing_coverage(dataset: Dataset) -> list[str]:
    """What the dataset does not cover, such as ``ni_category D``. Empty means full coverage."""
    seen = coverage(dataset)
    wanted: dict[str, Any] = {
        "ni_category": CATEGORIES,
        "tax_code_type": tuple(TAX_CODE_TYPES),
        "pay_frequency": tuple(PAY_FREQUENCIES),
        "director": ("yes",),
        "over_state_pension_age": ("yes",),
    }
    return [
        f"{field} {value}"
        for field, values in wanted.items()
        for value in values
        if not seen[field].get(value)
    ]


def check_integrity(dataset: Dataset) -> list[str]:
    """Problems that would make the dataset misleading; empty when it is sound.

    Checks identifiers are unique, every record points at one that exists, payslips add
    up, and nothing looks like real personal data.
    """
    problems: list[str] = []
    employer_ids = {e.employer_id for e in dataset.employers}
    worker_ids = {w.worker_id for w in dataset.workers}
    run_ids = {r.run_id for r in dataset.pay_runs}
    for label, ids, total in (
        ("employer", employer_ids, len(dataset.employers)),
        ("worker", worker_ids, len(dataset.workers)),
        ("pay run", run_ids, len(dataset.pay_runs)),
        ("payslip", {p.payslip_id for p in dataset.payslips}, len(dataset.payslips)),
        ("NI number", {w.ni_number for w in dataset.workers}, len(dataset.workers)),
    ):
        if len(ids) != total:
            problems.append(f"{label} identifiers are not unique")
    if any(w.employer_id not in employer_ids for w in dataset.workers):
        problems.append("a worker points at an employer that does not exist")
    if {c.worker_id for c in dataset.contracts} != worker_ids:
        problems.append("contracts do not match workers one to one")
    runs = {r.run_id: r for r in dataset.pay_runs}
    by_worker = {w.worker_id: w for w in dataset.workers}
    for slip in dataset.payslips:
        run, worker = runs.get(slip.run_id), by_worker.get(slip.worker_id)
        if run is None or worker is None:
            problems.append(f"payslip {slip.payslip_id} points at a missing run or worker")
        elif run.employer_id != worker.employer_id or run.pay_frequency != worker.pay_frequency:
            problems.append(f"payslip {slip.payslip_id} is in another employer or frequency's run")
        if slip.gross_pay - slip.tax - slip.employee_ni - slip.other_deductions != slip.net_pay:
            problems.append(f"payslip {slip.payslip_id} does not add up")
    for worker in dataset.workers:
        if not worker.name.startswith("Synthetic "):
            problems.append(f"worker {worker.worker_id} has a name that is not a placeholder")
        if not worker.email.endswith("@" + SYNTHETIC_EMAIL_DOMAIN):
            problems.append(f"worker {worker.worker_id} has a real-looking email")
        if not worker.ni_number.startswith(SYNTHETIC_NI_PREFIX):
            problems.append(f"worker {worker.worker_id} has an NI number that could be real")
    return problems


WORKER_COLUMNS: tuple[str, ...] = (
    "worker_id",
    "employer_id",
    "employee_number",
    "ni_number",
    "date_of_birth",
    "tax_code",
    "tax_code_type",
    "ni_category",
    "pay_frequency",
    "is_director",
    "over_state_pension_age",
    "annual_salary",
)


def worker_rows(dataset: Dataset) -> list[dict[str, str]]:
    """One row per worker, with the contract salary, as text ready for the finance CSV."""
    salary = {c.worker_id: c.annual_salary for c in dataset.contracts}
    return [
        {
            "worker_id": w.worker_id,
            "employer_id": w.employer_id,
            "employee_number": w.employee_number,
            "ni_number": w.ni_number,
            "date_of_birth": w.date_of_birth.isoformat(),
            "tax_code": w.tax_code,
            "tax_code_type": w.tax_code_type,
            "ni_category": w.ni_category,
            "pay_frequency": w.pay_frequency,
            "is_director": "yes" if w.is_director else "no",
            "over_state_pension_age": "yes" if w.over_state_pension_age else "no",
            "annual_salary": fixed(salary[w.worker_id]),
        }
        for w in dataset.workers
    ]


def workers_csv(dataset: Dataset) -> bytes:
    """The workers as the shared finance CSV (UTF-8 with BOM, every field quoted)."""
    return csv_bytes(WORKER_COLUMNS, worker_rows(dataset))


__all__ = [
    "MINIMUM_WORKERS",
    "PAYSLIPS_PER_HOUR_TARGET",
    "PAY_FREQUENCIES",
    "SCALES",
    "TAX_CODE_TYPES",
    "WORKER_COLUMNS",
    "Contract",
    "Dataset",
    "Employer",
    "PayRun",
    "Payslip",
    "Scale",
    "SyntheticDataError",
    "Worker",
    "check_integrity",
    "coverage",
    "dataset_fingerprint",
    "generate_dataset",
    "missing_coverage",
    "worker_rows",
    "workers_csv",
]
