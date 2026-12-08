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
    WORKER_COLUMNS,
    Contract,
    Dataset,
    Employer,
    Scale,
    SyntheticDataError,
    Worker,
    check_integrity,
    coverage,
    dataset_fingerprint,
    generate_dataset,
    make_pay_run,
    make_payslip,
    make_worker,
    missing_coverage,
    worker_rows,
    workers_csv,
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


def monthly_worker(category: str = "A", salary: str = "30000") -> tuple[Worker, Contract]:
    worker = replace(worker_at(0)[0], ni_category=category, pay_frequency="monthly")
    return worker, Contract(worker.worker_id, date(2020, 1, 6), D(salary), 37)


def test_pay_periods_run_from_the_start_of_the_tax_year() -> None:
    first = make_pay_run("ER00001", "monthly", 0)
    assert (first.period_start, first.period_end) == (date(2026, 4, 6), date(2026, 5, 5))
    last = make_pay_run("ER00001", "monthly", 11)
    assert (last.period_start, last.period_end) == (date(2027, 3, 6), date(2027, 4, 5))
    week = make_pay_run("ER00001", "weekly", 51)
    assert week.period_end == date(2027, 4, 4)
    assert make_pay_run("ER00001", "fortnightly", 25).period_end == date(2027, 4, 4)
    assert make_pay_run("ER00001", "four_weekly", 12).period_end == date(2027, 4, 4)
    assert first.run_id == "ER00001-monthly-01" and first.payment_date == first.period_end


def test_a_payslip_adds_up_and_has_the_expected_figures() -> None:
    worker, contract = monthly_worker()
    slip = make_payslip(make_pay_run("ER00001", "monthly", 0), worker, contract, 1)
    assert (slip.gross_pay, slip.tax, slip.employee_ni) == (D("2500.00"), D("290.50"), D("116.20"))
    assert slip.other_deductions == D("125.00")
    assert slip.net_pay == D("1968.30")
    assert slip.payslip_id == f"ER00001-monthly-01-{worker.worker_id}"


def test_every_third_worker_has_no_other_deduction() -> None:
    worker, contract = monthly_worker()
    slip = make_payslip(make_pay_run("ER00001", "monthly", 0), worker, contract, 3)
    assert slip.other_deductions == D("0.00") and slip.net_pay == D("2093.30")


def test_category_c_pays_no_employee_ni() -> None:
    worker, contract = monthly_worker(category="C")
    slip = make_payslip(make_pay_run("ER00001", "monthly", 0), worker, contract, 3)
    assert slip.employee_ni == D("0.00")


def test_pay_below_the_free_pay_has_no_tax_or_ni() -> None:
    worker, contract = monthly_worker(salary="6000")
    slip = make_payslip(make_pay_run("ER00001", "monthly", 0), worker, contract, 3)
    assert (slip.tax, slip.employee_ni) == (D("0.00"), D("0.00"))
    assert slip.net_pay == slip.gross_pay == D("500.00")


def test_the_same_seed_always_gives_the_same_dataset() -> None:
    first = dataset_fingerprint(generate_dataset(SMOKE, 450))
    assert first == dataset_fingerprint(generate_dataset(SMOKE, 450))
    assert len(first) == 64


def test_a_different_seed_gives_a_different_dataset() -> None:
    assert dataset_fingerprint(generate_dataset(SMOKE, 1)) != dataset_fingerprint(
        generate_dataset(SMOKE, 2)
    )


def test_adding_employers_does_not_change_the_ones_already_generated() -> None:
    small = generate_dataset(Scale("a", 2, 40, 1), 7)
    large = generate_dataset(Scale("b", 3, 40, 1), 7)
    assert small.workers == large.workers[:80]
    assert small.contracts == large.contracts[:80]
    assert small.employers == large.employers[:2]


def test_the_counts_match_the_scale() -> None:
    data = generate_dataset(SMOKE, 450)
    assert len(data.employers) == 2
    assert len(data.workers) == len(data.contracts) == 80
    assert len(data.payslips) == SMOKE.payslips == 160
    assert {r.pay_frequency for r in data.pay_runs} == set(PAY_FREQUENCIES)


def test_the_smoke_dataset_covers_every_category_code_type_and_frequency() -> None:
    data = generate_dataset(SMOKE, 450)
    assert missing_coverage(data) == []
    seen = coverage(data)
    assert set(seen["ni_category"]) == set(CATEGORIES)
    assert set(seen["tax_code_type"]) == set(TAX_CODE_TYPES)
    assert seen["director"]["yes"] >= 2 and seen["over_state_pension_age"]["yes"] >= 1


def test_a_gap_in_coverage_is_named() -> None:
    data = generate_dataset(SMOKE, 450)
    without_d = replace(data, workers=tuple(w for w in data.workers if w.ni_category != "D"))
    assert "ni_category D" in missing_coverage(without_d)


def test_the_seed_must_be_a_whole_number() -> None:
    for bad in ("450", 4.5, True):
        with pytest.raises(SyntheticDataError, match="seed"):
            generate_dataset(SMOKE, bad)  # type: ignore[arg-type]


def test_the_volume_scale_makes_fifty_thousand_payslips_for_one_employer() -> None:
    data = generate_dataset(SCALES["volume"], 450)
    assert len(data.employers) == 1
    assert len(data.workers) == len(data.payslips) == 50_000


def smoke() -> Dataset:
    return generate_dataset(SMOKE, 450)


def test_the_volume_dataset_is_sound() -> None:
    assert check_integrity(generate_dataset(SCALES["volume"], 450)) == []


def test_the_smoke_dataset_is_sound() -> None:
    assert check_integrity(smoke()) == []


def test_a_payslip_that_does_not_add_up_is_caught() -> None:
    data = smoke()
    first = replace(data.payslips[0], net_pay=data.payslips[0].net_pay + 1)
    bad = replace(data, payslips=(first, *data.payslips[1:]))
    assert any("does not add up" in p for p in check_integrity(bad))


def test_real_looking_names_emails_and_ni_numbers_are_caught() -> None:
    data = smoke()
    first = data.workers[0]
    for change, message in (
        ({"name": "Jane Smith"}, "not a placeholder"),
        ({"email": "jane@example.com"}, "real-looking email"),
        ({"ni_number": "AB123456C"}, "could be real"),
    ):
        bad = replace(data, workers=(replace(first, **change), *data.workers[1:]))
        assert any(message in p for p in check_integrity(bad)), message


def test_duplicate_identifiers_and_missing_contracts_are_caught() -> None:
    data = smoke()
    twice = replace(data, workers=(data.workers[0], *data.workers))
    assert "worker identifiers are not unique" in check_integrity(twice)
    fewer = replace(data, contracts=data.contracts[1:])
    assert "contracts do not match workers one to one" in check_integrity(fewer)


def test_a_payslip_in_another_employers_run_is_caught() -> None:
    data = smoke()
    other = next(r for r in data.pay_runs if r.employer_id != data.payslips[0].run_id[:7])
    moved = replace(data.payslips[0], run_id=other.run_id)
    bad = replace(data, payslips=(moved, *data.payslips[1:]))
    assert any("another employer" in p for p in check_integrity(bad))


def example_data() -> Dataset:
    return generate_dataset(Scale("example", 1, MINIMUM_WORKERS, 1), 450)


def example_bytes() -> bytes:
    return workers_csv(example_data())


def test_worker_rows_have_the_columns_and_a_row_per_worker() -> None:
    rows = worker_rows(example_data())
    assert len(rows) == MINIMUM_WORKERS
    assert all(tuple(row) == WORKER_COLUMNS for row in rows)
    assert {r["is_director"] for r in rows} <= {"yes", "no"}


def test_the_workers_file_is_utf8_with_a_bom() -> None:
    assert example_bytes().startswith(b"\xef\xbb\xbf")


def test_worked_example_is_what_the_generator_produces() -> None:
    assert (HANDBOOK / "synthetic-payroll-workers-example.csv").read_bytes() == example_bytes()


def test_the_example_covers_every_ni_category() -> None:
    assert not [m for m in missing_coverage(example_data()) if m.startswith("ni_category")]


def test_the_handbook_page_names_every_worker_column() -> None:
    page = (HANDBOOK / "synthetic-payroll-dataset.md").read_text(encoding="utf-8")
    for column in WORKER_COLUMNS:
        assert f"`{column}`" in page, column
