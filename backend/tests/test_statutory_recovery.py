"""Statutory recovery rates and per-payment arithmetic (SNOV-443).

Covers the traceability acceptance criterion: every recovery and compensation
figure comes from a named rate that was in force on the payment's period date,
and a date with no rate fails rather than defaulting.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from app.core.statutory_recovery import (
    RECOVERY_RATE_ROWS,
    MissingRecoveryRateError,
    Scheme,
    StatutoryRecoveryError,
    line_recovery,
    percent_of,
    rate_in_force,
    require_money,
    sum_money,
)


def test_rate_rows_are_well_formed() -> None:
    seen: set[tuple[str, date]] = set()
    for row in RECOVERY_RATE_ROWS:
        assert row.effective_from <= row.effective_to
        assert row.percent > 0
        assert row.source_url.startswith("https://www.gov.uk/")
        key = (row.code, row.effective_from)
        assert key not in seen, f"duplicate rate row {key}"
        seen.add(key)


def test_no_rate_is_seeded_for_ssp() -> None:
    # SSP is not recoverable, so it must never carry a recovery rate.
    assert all(not row.code.startswith("SSP_") for row in RECOVERY_RATE_ROWS)


@pytest.mark.parametrize(
    ("code", "on", "percent"),
    [
        ("SMP_RECOVERY_PERCENT", date(2025, 4, 6), "92"),
        ("SMP_RECOVERY_PERCENT", date(2026, 4, 5), "92"),
        ("SMP_RECOVERY_PERCENT", date(2026, 4, 6), "92"),
        ("SPP_COMPENSATION_PERCENT", date(2027, 4, 5), "3"),
    ],
)
def test_rate_in_force_on_boundary_dates(code: str, on: date, percent: str) -> None:
    assert rate_in_force(code, on).percent == Decimal(percent)


def test_every_recoverable_scheme_has_both_rates_for_every_seeded_year() -> None:
    # A scheme missing either rate for a year would silently skip compensation.
    for scheme in ("SMP", "SPP"):
        for tax_year in ("2025/26", "2026/27"):
            codes = {
                row.code
                for row in RECOVERY_RATE_ROWS
                if row.scheme == scheme and row.tax_year == tax_year
            }
            assert codes == {f"{scheme}_RECOVERY_PERCENT", f"{scheme}_COMPENSATION_PERCENT"}


def test_rate_in_force_cites_its_tax_year_and_source() -> None:
    rate = rate_in_force("SMP_RECOVERY_PERCENT", date(2026, 6, 1))
    assert rate.tax_year == "2026/27"
    assert rate.scheme is Scheme.SMP
    assert rate.source_url.startswith("https://www.gov.uk/")


@pytest.mark.parametrize("on", [date(2024, 12, 1), date(2027, 4, 6)])
def test_missing_rate_outside_seeded_years_fails_loudly(on: date) -> None:
    with pytest.raises(MissingRecoveryRateError):
        rate_in_force("SMP_RECOVERY_PERCENT", on)


def test_unknown_rate_code_fails_loudly() -> None:
    with pytest.raises(MissingRecoveryRateError):
        rate_in_force("SMP_MADE_UP_PERCENT", date(2026, 6, 1))


def test_smp_small_employer_recovers_92_and_claims_3_percent() -> None:
    calc = line_recovery(Scheme.SMP, Decimal("1000.00"), date(2026, 6, 1), small_employer=True)
    assert calc.recoverable == Decimal("920.00")
    assert calc.compensation == Decimal("30.00")
    assert calc.claimable == Decimal("950.00")
    assert calc.recovery_rate is not None
    assert calc.recovery_rate.code == "SMP_RECOVERY_PERCENT"
    assert calc.compensation_rate is not None
    assert calc.compensation_rate.code == "SMP_COMPENSATION_PERCENT"


def test_spp_not_small_employer_recovers_but_claims_no_compensation() -> None:
    calc = line_recovery(Scheme.SPP, Decimal("500.00"), date(2026, 6, 1), small_employer=False)
    assert calc.recoverable == Decimal("460.00")
    assert calc.compensation == Decimal("0.00")
    assert calc.compensation_rate is None


def test_ssp_is_never_recoverable_and_cites_no_rate() -> None:
    calc = line_recovery(Scheme.SSP, Decimal("300.00"), date(2026, 6, 1), small_employer=True)
    assert calc.recoverable == Decimal("0.00")
    assert calc.compensation == Decimal("0.00")
    assert calc.recovery_rate is None
    assert calc.compensation_rate is None


def test_recovery_uses_rate_for_period_date_not_run_date() -> None:
    # A 2025/26 period is recovered on the 2025/26 rate, even if run later.
    calc = line_recovery(Scheme.SMP, Decimal("100.00"), date(2025, 5, 1), small_employer=True)
    assert calc.recovery_rate is not None
    assert calc.recovery_rate.tax_year == "2025/26"


def test_one_penny_payment_rounds_half_up_to_the_penny() -> None:
    # 0.01 * 92% = 0.0092 -> 0.01; 0.01 * 3% = 0.0003 -> 0.00.
    calc = line_recovery(Scheme.SMP, Decimal("0.01"), date(2026, 6, 1), small_employer=True)
    assert calc.recoverable == Decimal("0.01")
    assert calc.compensation == Decimal("0.00")


def test_half_penny_rounds_half_up() -> None:
    # 0.05 * 92% = 0.046 -> 0.05.
    assert percent_of(Decimal("0.05"), Decimal("92")) == Decimal("0.05")


def test_float_amount_is_refused() -> None:
    with pytest.raises(StatutoryRecoveryError):
        line_recovery(Scheme.SMP, 100.0, date(2026, 6, 1), small_employer=True)  # type: ignore[arg-type]


@pytest.mark.parametrize("value", ["12.345", Decimal("1.001")])
def test_more_than_two_decimal_places_is_refused(value: str | Decimal) -> None:
    with pytest.raises(StatutoryRecoveryError):
        require_money(value)


@pytest.mark.parametrize("value", [None, True, "abc", Decimal("NaN")])
def test_non_money_values_are_refused(value: object) -> None:
    with pytest.raises(StatutoryRecoveryError):
        require_money(value)


def test_sum_money_keeps_two_places() -> None:
    assert sum_money([]) == Decimal("0.00")
    assert sum_money([Decimal("0.10"), Decimal("0.20")]) == Decimal("0.30")
