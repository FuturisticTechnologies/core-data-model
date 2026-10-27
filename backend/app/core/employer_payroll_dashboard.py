"""Employer payroll summary, liabilities and year-to-date dashboard (SNOV-448).

An employer needs to see the wage bill and what is owed to HMRC without exporting
raw data. This module builds the numbers behind that view, per pay period and for
the tax year to date, from the stored pay run lines and run totals.

What it shows, per pay period and year to date, for the workforce and per worker:
gross pay, income tax, employee NI, employer NI, net pay and employer cost, plus
two liabilities: what is owed to HMRC, and what is payable to workers.

Rules the tests pin down:

* **Read-only and tenant-scoped.** It reads stored lines and run totals for one
  employer. A run or line that belongs to another employer is an error, not
  something to skip quietly: it means the caller's query did not scope the data.
* **Every total ties to the stored pay run totals**, to the penny, run by run,
  before any filter is applied. When ledger control totals are supplied the run
  totals must tie to those too. A figure that does not tie stops the dashboard.
* **A pay period with no run shows zero**, never a missing row.
* **Filters** narrow the view by pay period, pay frequency and cost centre; they
  never change what the stored totals are checked against.

Definitions (the tests and the handbook page both state these):

* employer cost = gross pay + employer NI, as in ``app.core.pay_run_ni_totals``;
* owed to HMRC = income tax + employee NI + employer NI;
* payable to workers = net pay.

This module holds pure functions over plain values, so the rules are testable
without a database. Money handling is shared with ``app.core.pay_run_ni_totals``.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.core.pay_run_ni_totals import ZERO, PayRunTotalsError, money
from app.core.report_export import csv_bytes, fixed

#: Check codes quoted in errors, so a failure can be found in the logs.
CHECK_STORED = "PR-DASH-01"
CHECK_LEDGER = "PR-DASH-02"

#: The five stored measures. Employer cost and the two liabilities are derived.
MEASURES: tuple[str, ...] = ("gross_pay", "income_tax", "employee_ni", "employer_ni", "net_pay")

#: Cost centre shown for a line that has none, so it is still counted and filterable.
NO_COST_CENTRE = "UNASSIGNED"


class DashboardError(ValueError):
    """An input to the dashboard is not valid."""


class TenantScopeError(DashboardError):
    """A run or line belongs to a different employer from the one being shown."""


class DashboardTieOutError(DashboardError):
    """A run's lines do not add up to the totals stored on the pay run."""


class LedgerMismatchError(DashboardError):
    """A run's stored totals do not equal the payroll ledger's control totals."""


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DashboardError(f"{name} must be a non-empty string")
    return value.strip()


def _amount(name: str, value: Any) -> Decimal:
    if value is None or value == "":
        raise DashboardError(f"{name} is missing")
    try:
        return money(value)
    except PayRunTotalsError as exc:
        raise DashboardError(f"{name}: {exc}") from exc


@dataclass(frozen=True)
class Totals:
    """The five stored measures, with the derived employer cost and liabilities."""

    gross_pay: Decimal = ZERO
    income_tax: Decimal = ZERO
    employee_ni: Decimal = ZERO
    employer_ni: Decimal = ZERO
    net_pay: Decimal = ZERO

    @property
    def employer_cost(self) -> Decimal:
        """Gross pay plus employer NI."""
        return self.gross_pay + self.employer_ni

    @property
    def hmrc_liability(self) -> Decimal:
        """Income tax plus employee NI plus employer NI."""
        return self.income_tax + self.employee_ni + self.employer_ni

    @property
    def payable_to_workers(self) -> Decimal:
        return self.net_pay

    def __add__(self, other: Totals) -> Totals:
        return Totals(
            gross_pay=self.gross_pay + other.gross_pay,
            income_tax=self.income_tax + other.income_tax,
            employee_ni=self.employee_ni + other.employee_ni,
            employer_ni=self.employer_ni + other.employer_ni,
            net_pay=self.net_pay + other.net_pay,
        )


def sum_totals(items: Iterable[Totals]) -> Totals:
    """Add up a collection of totals. An empty collection is zero, not an error."""
    total = Totals()
    for item in items:
        total = total + item
    return total


@dataclass(frozen=True)
class PayPeriod:
    """One pay period of the tax year, which the dashboard always shows."""

    period_id: str
    tax_year: str
    period_start: date
    period_end: date

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text("period_id", self.period_id))
        object.__setattr__(self, "tax_year", _text("tax_year", self.tax_year))
        if not isinstance(self.period_start, date) or not isinstance(self.period_end, date):
            raise DashboardError(f"period {self.period_id} needs a start and an end date")
        if self.period_end < self.period_start:
            raise DashboardError(f"period {self.period_id} ends before it starts")


@dataclass(frozen=True)
class RunLine:
    """One employee's stored figures in one pay run."""

    tenant_id: str
    pay_run_id: str
    employee_id: str
    gross_pay: Decimal
    income_tax: Decimal
    employee_ni: Decimal
    employer_ni: Decimal
    net_pay: Decimal
    other_deductions: Decimal = ZERO
    cost_centre: str = NO_COST_CENTRE

    def __post_init__(self) -> None:
        for name in ("tenant_id", "pay_run_id", "employee_id"):
            object.__setattr__(self, name, _text(name, getattr(self, name)))
        centre = self.cost_centre.strip() if isinstance(self.cost_centre, str) else ""
        object.__setattr__(self, "cost_centre", centre or NO_COST_CENTRE)
        for name in (*MEASURES, "other_deductions"):
            value = _amount(f"{self.employee_id} {name}", getattr(self, name))
            object.__setattr__(self, name, value)
        expected = self.gross_pay - self.income_tax - self.employee_ni - self.other_deductions
        if expected != self.net_pay:
            raise DashboardError(
                f"{self.employee_id} in run {self.pay_run_id}: gross less tax, NI and other "
                f"deductions is {expected}, not net {self.net_pay}"
            )

    @property
    def totals(self) -> Totals:
        return Totals(
            self.gross_pay, self.income_tax, self.employee_ni, self.employer_ni, self.net_pay
        )


@dataclass(frozen=True)
class PayRun:
    """A pay run's identity and the totals stored on it."""

    tenant_id: str
    pay_run_id: str
    period_id: str
    pay_frequency: str
    tax_year: str
    stored: Totals
    stored_employer_cost: Decimal

    def __post_init__(self) -> None:
        for name in ("tenant_id", "pay_run_id", "period_id", "tax_year"):
            object.__setattr__(self, name, _text(name, getattr(self, name)))
        frequency = _text("pay_frequency", self.pay_frequency).lower()
        object.__setattr__(self, "pay_frequency", frequency)
        cost = _amount(f"run {self.pay_run_id} stored employer cost", self.stored_employer_cost)
        object.__setattr__(self, "stored_employer_cost", cost)


def require_tenant(tenant_id: str, runs: Iterable[PayRun], lines: Iterable[RunLine]) -> None:
    """Raise unless every run and line belongs to ``tenant_id``.

    The dashboard never shows one employer's figures to another. Data that has not
    been scoped to the employer is refused whole rather than filtered here, because
    a query that returned another employer's rows is a defect to be found.
    """
    stray = sorted(
        {r.tenant_id for r in runs if r.tenant_id != tenant_id}
        | {line.tenant_id for line in lines if line.tenant_id != tenant_id}
    )
    if stray:
        raise TenantScopeError(
            f"data for {len(stray)} other tenant(s) was passed in for tenant {tenant_id}"
        )


def tie_out_run(run: PayRun, lines: Iterable[RunLine]) -> None:
    """Raise unless the run's lines add up to the totals stored on the pay run.

    Checked for the whole run, before any filter, so a cost-centre view can never
    hide a run that does not add up.
    """
    summed = sum_totals(line.totals for line in lines)
    problems: list[str] = []
    for name in MEASURES:
        stored, actual = getattr(run.stored, name), money(getattr(summed, name))
        if stored != actual:
            problems.append(
                f"{CHECK_STORED} {run.pay_run_id} {name}: stored {stored} vs lines {actual} "
                f"(difference {stored - actual})"
            )
    cost = money(summed.employer_cost)
    if run.stored_employer_cost != cost:
        problems.append(
            f"{CHECK_STORED} {run.pay_run_id} employer_cost: stored {run.stored_employer_cost} "
            f"vs lines {cost} (difference {run.stored_employer_cost - cost})"
        )
    if problems:
        raise DashboardTieOutError("; ".join(problems))


def reconcile_to_ledger(run: PayRun, ledger_totals: Mapping[str, Any]) -> None:
    """Raise unless the run's stored totals equal the ledger's control totals.

    The ledger supplies its own figure for each of the five measures. A measure it
    does not supply is an error, so missing evidence cannot pass as agreement.
    """
    problems: list[str] = []
    for name in MEASURES:
        if name not in ledger_totals:
            raise LedgerMismatchError(f"ledger evidence for run {run.pay_run_id} has no {name}")
        ledger = _amount(f"ledger {name} for run {run.pay_run_id}", ledger_totals[name])
        stored = getattr(run.stored, name)
        if stored != ledger:
            problems.append(
                f"{CHECK_LEDGER} {run.pay_run_id} {name}: run {stored} vs ledger {ledger} "
                f"(difference {stored - ledger})"
            )
    if problems:
        raise LedgerMismatchError("; ".join(problems))


@dataclass(frozen=True)
class Filters:
    """Narrows the view. Any filter left as ``None`` is not applied."""

    period_id: str | None = None
    pay_frequency: str | None = None
    cost_centre: str | None = None


@dataclass(frozen=True)
class PeriodRow:
    """One pay period's row. A period with no run has no run ids and zero totals."""

    period_id: str
    period_start: date
    period_end: date
    run_ids: tuple[str, ...]
    totals: Totals


def _check_periods(tax_year: str, periods: Sequence[PayPeriod]) -> list[PayPeriod]:
    if not periods:
        raise DashboardError("at least one pay period is needed")
    ordered = sorted(periods, key=lambda p: p.period_start)
    seen: set[str] = set()
    for period in ordered:
        if period.tax_year != tax_year:
            raise DashboardError(
                f"period {period.period_id} is in tax year {period.tax_year}, not {tax_year}"
            )
        if period.period_id in seen:
            raise DashboardError(f"period {period.period_id} is given twice")
        seen.add(period.period_id)
    return ordered


def period_rows(
    periods: Sequence[PayPeriod],
    runs_by_period: Mapping[str, Sequence[PayRun]],
    lines_by_run: Mapping[str, Sequence[RunLine]],
    cost_centre: str | None = None,
) -> list[PeriodRow]:
    """One row for every period in ``periods``, in date order, including empty ones.

    ``runs_by_period`` holds only the runs that passed the filters. A cost centre
    filter keeps only that cost centre's lines. A period that ends up with no
    lines shows zero.
    """
    rows: list[PeriodRow] = []
    for period in periods:
        runs = runs_by_period.get(period.period_id, ())
        lines = [
            line
            for run in runs
            for line in lines_by_run.get(run.pay_run_id, ())
            if cost_centre is None or line.cost_centre == cost_centre
        ]
        rows.append(
            PeriodRow(
                period_id=period.period_id,
                period_start=period.period_start,
                period_end=period.period_end,
                run_ids=tuple(sorted(run.pay_run_id for run in runs)),
                totals=sum_totals(line.totals for line in lines),
            )
        )
    return rows


@dataclass(frozen=True)
class WorkerYtd:
    """One worker's year-to-date position."""

    employee_id: str
    cost_centres: tuple[str, ...]
    totals: Totals


@dataclass(frozen=True)
class Dashboard:
    """The dashboard for one employer and tax year."""

    tenant_id: str
    tax_year: str
    filters: Filters
    as_at_period_id: str
    periods: tuple[PeriodRow, ...]
    ytd: Totals
    workers: tuple[WorkerYtd, ...]
    ledger_checked: bool


def build_dashboard(
    tenant_id: str,
    tax_year: str,
    periods: Sequence[PayPeriod],
    runs: Iterable[PayRun],
    lines: Iterable[RunLine],
    *,
    filters: Filters | None = None,
    ledger_totals: Mapping[str, Mapping[str, Any]] | None = None,
) -> Dashboard:
    """Build the dashboard for ``tenant_id`` and ``tax_year``.

    ``periods`` is every pay period of the year, so periods with no run still
    appear, as zero. Year to date is as at the filtered period, or otherwise the
    latest period that has a run (the first period if none has).

    Raises if any run or line belongs to another employer, if a run's lines do not
    add up to its stored totals, or if ``ledger_totals`` is given and a run does
    not tie to it. ``ledger_totals`` is keyed by pay run id and must cover every run.
    """
    tenant_id = _text("tenant_id", tenant_id)
    filters = filters or Filters()
    ordered = _check_periods(tax_year, periods)
    period_ids = {p.period_id for p in ordered}
    run_list, line_list = list(runs), list(lines)
    require_tenant(tenant_id, run_list, line_list)

    runs_by_id: dict[str, PayRun] = {}
    for run in run_list:
        if run.pay_run_id in runs_by_id:
            raise DashboardError(f"run {run.pay_run_id} is given twice")
        if run.tax_year != tax_year:
            raise DashboardError(
                f"run {run.pay_run_id} is in tax year {run.tax_year}, not {tax_year}"
            )
        if run.period_id not in period_ids:
            raise DashboardError(f"run {run.pay_run_id} is in unknown period {run.period_id}")
        runs_by_id[run.pay_run_id] = run

    lines_by_run: dict[str, list[RunLine]] = defaultdict(list)
    for line in line_list:
        if line.pay_run_id not in runs_by_id:
            raise DashboardError(f"line for {line.employee_id} is in unknown run {line.pay_run_id}")
        lines_by_run[line.pay_run_id].append(line)

    for run in runs_by_id.values():
        tie_out_run(run, lines_by_run.get(run.pay_run_id, []))
        if ledger_totals is not None:
            if run.pay_run_id not in ledger_totals:
                raise LedgerMismatchError(f"no ledger evidence for run {run.pay_run_id}")
            reconcile_to_ledger(run, ledger_totals[run.pay_run_id])

    if filters.period_id is not None and filters.period_id not in period_ids:
        raise DashboardError(f"unknown pay period {filters.period_id}")
    wanted = filters.pay_frequency.strip().lower() if filters.pay_frequency else None
    runs_by_period: dict[str, list[PayRun]] = defaultdict(list)
    for run in runs_by_id.values():
        if wanted is None or run.pay_frequency == wanted:
            runs_by_period[run.period_id].append(run)

    if filters.period_id is not None:
        as_at = next(p for p in ordered if p.period_id == filters.period_id)
    else:
        with_runs = [p for p in ordered if runs_by_period.get(p.period_id)]
        as_at = with_runs[-1] if with_runs else ordered[0]

    rows = period_rows(ordered, runs_by_period, lines_by_run, filters.cost_centre)
    shown = [r for r in rows if filters.period_id is None or r.period_id == filters.period_id]
    to_date = [r for r in rows if r.period_start <= as_at.period_start]

    worker_totals: dict[str, Totals] = {}
    worker_centres: dict[str, set[str]] = defaultdict(set)
    year_to_date = {r.period_id for r in to_date}
    for period_id in year_to_date:
        for run in runs_by_period.get(period_id, ()):
            for line in lines_by_run.get(run.pay_run_id, ()):
                if filters.cost_centre is not None and line.cost_centre != filters.cost_centre:
                    continue
                worker_totals[line.employee_id] = (
                    worker_totals.get(line.employee_id, Totals()) + line.totals
                )
                worker_centres[line.employee_id].add(line.cost_centre)

    return Dashboard(
        tenant_id=tenant_id,
        tax_year=tax_year,
        filters=filters,
        as_at_period_id=as_at.period_id,
        periods=tuple(shown),
        ytd=sum_totals(r.totals for r in to_date),
        workers=tuple(
            WorkerYtd(employee, tuple(sorted(worker_centres[employee])), totals)
            for employee, totals in sorted(worker_totals.items())
        ),
        ledger_checked=ledger_totals is not None,
    )


EXPORT_COLUMNS: tuple[str, ...] = (
    "row_type",
    "tenant_id",
    "tax_year",
    "period_id",
    "period_start",
    "period_end",
    "employee_id",
    "cost_centres",
    "run_count",
    "gross_pay",
    "income_tax",
    "employee_ni",
    "employer_ni",
    "net_pay",
    "employer_cost",
    "hmrc_liability",
    "payable_to_workers",
)


def _figures(totals: Totals) -> dict[str, str]:
    return {
        "gross_pay": fixed(totals.gross_pay),
        "income_tax": fixed(totals.income_tax),
        "employee_ni": fixed(totals.employee_ni),
        "employer_ni": fixed(totals.employer_ni),
        "net_pay": fixed(totals.net_pay),
        "employer_cost": fixed(totals.employer_cost),
        "hmrc_liability": fixed(totals.hmrc_liability),
        "payable_to_workers": fixed(totals.payable_to_workers),
    }


def export_rows(dashboard: Dashboard) -> list[dict[str, str]]:
    """One row per shown period, then the year-to-date total, then one row per worker.

    Every row carries the tenant and tax year, so a file stands on its own as
    evidence. A period with no run is a row of zeros with ``run_count`` ``0``.
    """
    base = {"tenant_id": dashboard.tenant_id, "tax_year": dashboard.tax_year}
    rows: list[dict[str, str]] = []
    for period in dashboard.periods:
        rows.append(
            {
                **base,
                "row_type": "period",
                "period_id": period.period_id,
                "period_start": period.period_start.isoformat(),
                "period_end": period.period_end.isoformat(),
                "run_count": str(len(period.run_ids)),
                **_figures(period.totals),
            }
        )
    rows.append(
        {**base, "row_type": "ytd_total", "period_id": dashboard.as_at_period_id}
        | _figures(dashboard.ytd)
    )
    for worker in dashboard.workers:
        rows.append(
            {
                **base,
                "row_type": "ytd_worker",
                "period_id": dashboard.as_at_period_id,
                "employee_id": worker.employee_id,
                "cost_centres": ";".join(worker.cost_centres),
                **_figures(worker.totals),
            }
        )
    return rows


def export_csv(dashboard: Dashboard) -> bytes:
    """The dashboard as the finance CSV (UTF-8 with BOM, every field quoted)."""
    return csv_bytes(EXPORT_COLUMNS, export_rows(dashboard))


__all__ = [
    "CHECK_LEDGER",
    "CHECK_STORED",
    "EXPORT_COLUMNS",
    "MEASURES",
    "NO_COST_CENTRE",
    "Dashboard",
    "DashboardError",
    "DashboardTieOutError",
    "Filters",
    "LedgerMismatchError",
    "PayPeriod",
    "PayRun",
    "PeriodRow",
    "RunLine",
    "TenantScopeError",
    "Totals",
    "WorkerYtd",
    "build_dashboard",
    "export_csv",
    "export_rows",
    "period_rows",
    "reconcile_to_ledger",
    "require_tenant",
    "sum_totals",
    "tie_out_run",
]
