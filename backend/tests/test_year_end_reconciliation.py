"""Year-end tax and NI reconciliation against pay run totals (SNOV-459).

Checks that employee-level tax and NI are summed per tax year, reconciled to the pay run
totals, and that each difference is listed by pay run and by employee with its cause.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.year_end_reconciliation import (
    Cause,
    EmployeeRunLine,
    EmployeeYearEnd,
    Measure,
    PayRunTotals,
    ReconciliationError,
    validate_inputs,
)

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"


def run(run_id: str, pay_date: date, tax: str, ni: str, er: str) -> PayRunTotals:
    return PayRunTotals(run_id, pay_date, D(tax), D(ni), D(er))


def line(run_id: str, employee: str, tax: str, ni: str, er: str) -> EmployeeRunLine:
    return EmployeeRunLine(run_id, employee, D(tax), D(ni), D(er))


def year_end(year: str, employee: str, tax: str, ni: str, er: str) -> EmployeeYearEnd:
    return EmployeeYearEnd(year, employee, D(tax), D(ni), D(er))


def runs() -> list[PayRunTotals]:
    return [
        run("R-2026-03", date(2026, 3, 31), "350.00", "140.00", "175.00"),
        run("R-2026-04", date(2026, 4, 30), "310.00", "124.00", "155.00"),
        run("R-2026-05", date(2026, 5, 29), "220.00", "132.00", "165.01"),
    ]


def lines() -> list[EmployeeRunLine]:
    return [
        line("R-2026-03", "E1", "200", "80", "100"),
        line("R-2026-03", "E2", "100", "40", "50"),
        line("R-2026-03", "E3", "50", "20", "25"),
        line("R-2026-04", "E1", "210", "84", "105"),
        line("R-2026-04", "E2", "100", "40", "50"),
        line("R-2026-05", "E1", "220", "88", "110"),
        line("R-2026-05", "E2", "110", "44", "55"),
    ]


def recorded() -> list[EmployeeYearEnd]:
    return [
        year_end("2025/26", "E1", "200", "80", "100"),
        year_end("2025/26", "E2", "100", "40", "50"),
        year_end("2025/26", "E3", "50", "20", "25"),
        year_end("2026/27", "E1", "430", "172", "215"),
        year_end("2026/27", "E2", "220", "84", "105"),
        year_end("2026/27", "E3", "50", "20", "25"),
    ]


def test_a_pay_run_knows_its_tax_year_from_its_pay_date() -> None:
    assert runs()[0].tax_year == "2025/26"
    assert runs()[1].tax_year == "2026/27"
    assert run("R", date(2026, 4, 5), "0", "0", "0").tax_year == "2025/26"
    assert run("R", date(2026, 4, 6), "0", "0", "0").tax_year == "2026/27"


def test_amounts_are_rounded_to_the_penny_and_floats_are_refused() -> None:
    assert line("R", "E", "1.005", "0", "0").tax == D("1.01")
    with pytest.raises(ReconciliationError, match="float"):
        EmployeeRunLine("R", "E", 1.5, D(0), D(0))  # type: ignore[arg-type]
    with pytest.raises(ReconciliationError, match="run R-1 tax"):
        PayRunTotals("R-1", date(2026, 4, 30), "abc", D(0), D(0))  # type: ignore[arg-type]


def test_identifiers_must_not_be_blank() -> None:
    with pytest.raises(ReconciliationError, match="run_id"):
        run(" ", date(2026, 4, 30), "0", "0", "0")
    with pytest.raises(ReconciliationError, match="employee_id"):
        line("R", " ", "0", "0", "0")


def test_duplicates_and_stray_lines_are_refused() -> None:
    with pytest.raises(ReconciliationError, match="listed more than once"):
        validate_inputs([*runs(), runs()[0]], lines())
    with pytest.raises(ReconciliationError, match="more than one line"):
        validate_inputs(runs(), [*lines(), lines()[0]])
    with pytest.raises(ReconciliationError, match="not given: R-9"):
        validate_inputs(runs(), [*lines(), line("R-9", "E1", "1", "1", "1")])
