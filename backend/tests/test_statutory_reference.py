"""Statutory payment reference data (SNOV-442).

Four groups:

* The seed is well-formed: no overlapping rows per code, valid units, and every
  row cites a source.
* The Postgres migration carries exactly the same rows as ``SEED_ROWS``, so the
  dev database and production cannot drift apart silently.
* Tax-year arithmetic, including the 5 and 6 April boundaries where rates change.
* The lookup returns the value in force on a date, so a prior period is paid on
  the rates that applied then, and a missing value fails loudly.
"""
from __future__ import annotations

import asyncio
import importlib.util
from datetime import date
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

import pytest
from app.core.config import get_settings
from app.core.statutory_reference import (
    SEED_ROWS,
    MissingStatutoryReferenceError,
    seed_statutory_reference,
    tax_year_for,
    value_in_force,
    values_in_force,
)
from app.models.statutory import STATUTORY_UNITS
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "db"
    / "migrations"
    / "versions"
    / "20261202_0003_statutory_reference_data.py"
)


def _load_migration():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("statutory_migration", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- Seed integrity ---------------------------------------------------------


def test_seed_rows_are_well_formed() -> None:
    for row in SEED_ROWS:
        assert row["unit"] in STATUTORY_UNITS, row["code"]
        assert row["value"] >= 0, row["code"]
        effective_to = row["effective_to"]
        assert effective_to is None or effective_to >= row["effective_from"], row["code"]
        assert row["source_url"], f"{row['code']} has no source"


def test_seed_rows_do_not_overlap_within_a_code() -> None:
    by_code: dict[str, list[dict[str, object]]] = {}
    for row in SEED_ROWS:
        by_code.setdefault(str(row["code"]), []).append(row)
    for code, rows in by_code.items():
        ordered = sorted(rows, key=lambda r: r["effective_from"])  # type: ignore[arg-type,return-value]
        for earlier, later in pairwise(ordered):
            assert earlier["effective_to"] < later["effective_from"], code  # type: ignore[operator]


def test_seed_codes_are_unique_per_effective_from() -> None:
    keys = [(row["code"], row["effective_from"]) for row in SEED_ROWS]
    assert len(keys) == len(set(keys))


def test_migration_seed_matches_canonical_seed() -> None:
    migration = _load_migration()
    assert migration.revision == "20261202_0003"
    assert migration.down_revision == "20260501_0002"

    migrated = [
        {
            "tax_year": tax_year,
            "code": code,
            "description": description,
            "value": Decimal(value),
            "unit": unit,
            "effective_from": effective_from,
            "effective_to": effective_to,
            "source_url": source_url,
        }
        for (
            tax_year,
            code,
            description,
            value,
            unit,
            effective_from,
            effective_to,
            source_url,
        ) in migration.SEED
    ]

    def _key(row: dict[str, object]) -> tuple[str, date]:
        return (str(row["code"]), row["effective_from"])  # type: ignore[return-value]

    assert sorted(migrated, key=_key) == sorted(SEED_ROWS, key=_key)


# --- Tax year arithmetic ----------------------------------------------------


@pytest.mark.parametrize(
    ("on", "expected"),
    [
        (date(2026, 4, 5), "2025/26"),
        (date(2026, 4, 6), "2026/27"),
        (date(2027, 4, 5), "2026/27"),
        (date(2027, 4, 6), "2027/28"),
        (date(2026, 1, 1), "2025/26"),
        (date(2099, 12, 31), "2099/00"),
    ],
)
def test_tax_year_for_respects_the_6_april_boundary(on: date, expected: str) -> None:
    assert tax_year_for(on) == expected


# --- Lookup behaviour against a seeded database -----------------------------


@pytest.fixture
def seeded_database(client: TestClient) -> str:
    """The app has started, so the SQLite schema exists and is seeded.

    Returns the database URL. The lookups run in their own event loop with their
    own engine, so they never share a connection with the app.
    """
    return get_settings().database_url


def _run_lookup(database_url: str, body):  # type: ignore[no-untyped-def]
    async def runner():  # type: ignore[no-untyped-def]
        engine = create_async_engine(database_url)
        try:
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            async with session_factory() as session:
                return await body(session)
        finally:
            await engine.dispose()

    return asyncio.run(runner())


def test_prior_period_uses_the_rate_in_force_at_the_time(seeded_database: str) -> None:
    async def body(session):  # type: ignore[no-untyped-def]
        return {
            "ssp_2025": (await value_in_force(session, "SSP_WEEKLY_RATE", date(2025, 6, 1))).value,
            "ssp_last_old": (
                await value_in_force(session, "SSP_WEEKLY_RATE", date(2026, 4, 5))
            ).value,
            "ssp_first_new": (
                await value_in_force(session, "SSP_WEEKLY_RATE", date(2026, 4, 6))
            ).value,
            "ssp_now": (await value_in_force(session, "SSP_WEEKLY_RATE", date(2026, 12, 2))).value,
        }

    values = _run_lookup(seeded_database, body)
    assert values["ssp_2025"] == Decimal("118.75")
    assert values["ssp_last_old"] == Decimal("118.75")
    assert values["ssp_first_new"] == Decimal("123.25")
    assert values["ssp_now"] == Decimal("123.25")


def test_maternity_rate_change_on_5_april_is_picked_up_on_the_day(seeded_database: str) -> None:
    async def body(session):  # type: ignore[no-untyped-def]
        before = await value_in_force(session, "SMP_FLAT_RATE", date(2026, 4, 4))
        on_the_day = await value_in_force(session, "SMP_FLAT_RATE", date(2026, 4, 5))
        return before.value, on_the_day.value

    before, on_the_day = _run_lookup(seeded_database, body)
    assert before == Decimal("187.18")
    assert on_the_day == Decimal("194.32")


def test_ssp_waiting_days_are_abolished_from_6_april_2026(seeded_database: str) -> None:
    async def body(session):  # type: ignore[no-untyped-def]
        old = await value_in_force(session, "SSP_WAITING_DAYS", date(2026, 4, 5))
        new = await value_in_force(session, "SSP_WAITING_DAYS", date(2026, 4, 6))
        return old.value, new.value

    old, new = _run_lookup(seeded_database, body)
    assert old == Decimal("3")
    assert new == Decimal("0")


def test_values_in_force_returns_one_value_per_code(seeded_database: str) -> None:
    async def body(session):  # type: ignore[no-untyped-def]
        return await values_in_force(session, date(2026, 6, 1))

    values = _run_lookup(seeded_database, body)
    assert values["SSP_WEEKLY_RATE"].value == Decimal("123.25")
    assert values["SMP_FLAT_RATE"].value == Decimal("194.32")
    assert values["SPP_FLAT_RATE"].value == Decimal("194.32")
    # The 2026/27 LEL is deliberately not seeded, so it is absent rather than guessed.
    assert "LEL_WEEKLY" not in values


def test_missing_value_fails_loudly_rather_than_defaulting(seeded_database: str) -> None:
    async def body(session):  # type: ignore[no-untyped-def]
        await value_in_force(session, "LEL_WEEKLY", date(2026, 6, 1))

    with pytest.raises(MissingStatutoryReferenceError):
        _run_lookup(seeded_database, body)


def test_unknown_code_fails_loudly(seeded_database: str) -> None:
    async def body(session):  # type: ignore[no-untyped-def]
        await value_in_force(session, "NOT_A_REAL_CODE", date(2026, 6, 1))

    with pytest.raises(MissingStatutoryReferenceError):
        _run_lookup(seeded_database, body)


def test_seeding_is_idempotent(seeded_database: str) -> None:
    async def body(session):  # type: ignore[no-untyped-def]
        return await seed_statutory_reference(session)

    assert _run_lookup(seeded_database, body) == 0
