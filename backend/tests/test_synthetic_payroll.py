"""Synthetic payroll dataset for performance and volume testing (SNOV-450).

Checks the scale presets, that the same seed always gives the same data, that the
workforce covers every NI category, tax code type and pay frequency, that records
agree with each other, and that nothing in the data could be a real person.
"""
from __future__ import annotations

import random
from dataclasses import FrozenInstanceError, replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.ni_reference import CATEGORIES
from app.core.synthetic_payroll import (
    MINIMUM_WORKERS,
    PAY_FREQUENCIES,
    PAYSLIPS_PER_HOUR_TARGET,
    SCALES,
    TAX_CODE_TYPES,
    Contract,
    Employer,
    Scale,
    SyntheticDataError,
    Worker,
    make_worker,
)

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"
SMOKE = SCALES["smoke"]


def test_a_scale_counts_workers_and_payslips() -> None:
    assert SMOKE.workers == 80 and SMOKE.payslips == 160


def test_the_volume_scale_is_one_hour_at_the_payslip_target() -> None:
    volume = SCALES["volume"]
    assert volume.employers == 1
    assert volume.payslips == PAYSLIPS_PER_HOUR_TARGET == 50_000
    assert volume.hours_at_target() == D(1)


def test_the_tenancy_scale_has_many_employers() -> None:
    assert SCALES["tenancy"].employers >= 500


def test_a_scale_must_be_positive_whole_numbers_and_big_enough_to_cover_the_mix() -> None:
    for bad in (0, -1, 1.5, True):
        with pytest.raises(SyntheticDataError, match="positive whole number"):
            Scale("x", employers=bad, workers_per_employer=20, pay_runs=1)  # type: ignore[arg-type]
    with pytest.raises(SyntheticDataError, match=f"at least {MINIMUM_WORKERS}"):
        Scale("x", employers=1, workers_per_employer=MINIMUM_WORKERS - 1, pay_runs=1)
    assert Scale("x", employers=1, workers_per_employer=MINIMUM_WORKERS, pay_runs=1).workers == 16


def test_records_cannot_be_changed_after_they_are_made() -> None:
    employer = Employer("ER00001", "Synthetic Employer 00001", "999/SY00001")
    with pytest.raises(FrozenInstanceError):
        employer.name = "Real Ltd"  # type: ignore[misc]


def worker_at(position: int, seed: int = 1) -> tuple[Worker, Contract]:
    return make_worker(random.Random(f"{seed}/employer/0"), seed, "ER00001", position, position)


def test_the_first_workers_force_every_category_tax_code_type_and_frequency() -> None:
    staff = [worker_at(i)[0] for i in range(MINIMUM_WORKERS)]
    assert [w.ni_category for w in staff] == list(CATEGORIES)
    assert [w.tax_code_type for w in staff[: len(TAX_CODE_TYPES)]] == list(TAX_CODE_TYPES)
    assert [w.pay_frequency for w in staff[: len(PAY_FREQUENCIES)]] == list(PAY_FREQUENCIES)


def test_a_tax_code_belongs_to_its_type() -> None:
    for i in range(40):
        worker = worker_at(i)[0]
        assert worker.tax_code in TAX_CODE_TYPES[worker.tax_code_type]


def test_over_pension_age_means_category_c_and_an_age_of_67_or_more() -> None:
    for i in range(60):
        worker = worker_at(i)[0]
        age = 2026 - worker.date_of_birth.year
        assert worker.over_state_pension_age == (worker.ni_category == "C")
        if worker.over_state_pension_age:
            assert age >= 67
        else:
            assert age < 67


def test_young_categories_are_young() -> None:
    for i in range(60):
        worker = worker_at(i)[0]
        if worker.ni_category in ("M", "H"):
            assert 2026 - worker.date_of_birth.year <= 20


def test_the_first_worker_of_an_employer_is_a_director() -> None:
    assert worker_at(0)[0].is_director


def test_workers_are_placeholders_with_never_issued_ni_numbers() -> None:
    worker = worker_at(5)[0]
    assert worker.name == "Synthetic Worker 0000006"
    assert worker.email == "worker0000006@synthetic.invalid"
    assert worker.ni_number.startswith("QQ") and len(worker.ni_number) == 9


def test_salaries_are_in_range_and_directors_earn_more() -> None:
    staff = [worker_at(i) for i in range(60)]
    for worker, contract in staff:
        low, high = (60_000, 150_000) if worker.is_director else (12_000, 90_000)
        assert low <= contract.annual_salary < high
        assert contract.annual_salary % 500 == 0
        assert contract.hours_per_week in (16, 24, 37, 40)


def test_the_same_stream_gives_the_same_worker() -> None:
    assert worker_at(7, seed=9) == worker_at(7, seed=9)
