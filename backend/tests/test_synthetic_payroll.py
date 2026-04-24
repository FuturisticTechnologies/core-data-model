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
