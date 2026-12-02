"""The security contract documents match the running code (SNOV-361).

``docs/handbook/security-headers.csv`` and ``security-header-contract.md`` are
written by hand. These tests stop them drifting: a header added to the code and
not documented, a documented value that no longer matches, a pinned test that
was renamed or deleted, or an exemption added without updating the page.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from app import main
from starlette.responses import Response

ROOT = Path(__file__).resolve().parents[2]
INVENTORY = ROOT / "docs" / "handbook" / "security-headers.csv"
CONTRACT = ROOT / "docs" / "handbook" / "security-header-contract.md"
TESTS_DIR = ROOT / "backend" / "tests"

HSTS = "Strict-Transport-Security"


def _rows() -> list[dict[str, str]]:
    with INVENTORY.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _runtime(env: str) -> dict[str, str]:
    original = main.settings.app_env
    main.settings.app_env = env  # type: ignore[assignment]
    try:
        response = Response()
        main._apply_security_headers(response)
        # content-length is set by Starlette for any Response, not a security header.
        return {
            key.lower(): value
            for key, value in response.headers.items()
            if key.lower() != "content-length"
        }
    finally:
        main.settings.app_env = original  # type: ignore[assignment]


def _test_names() -> set[str]:
    names: set[str] = set()
    for path in TESTS_DIR.glob("test_*.py"):
        names.update(re.findall(r"^def (test_\w+)\(", path.read_text(encoding="utf-8"), re.M))
    return names


def test_inventory_lists_every_runtime_header_exactly_once() -> None:
    documented = [row["header"].lower() for row in _rows()]
    assert len(documented) == len(set(documented)), "duplicate header rows"
    runtime = set(_runtime("development")) | {HSTS.lower()}
    assert set(documented) == runtime


def test_inventory_values_match_the_runtime_values() -> None:
    dev = _runtime("development")
    prod = _runtime("production")
    for row in _rows():
        name = row["header"].lower()
        source = prod if row["applies_in"] == "production only" else dev
        assert source[name] == row["exact_value"], row["header"]


def test_every_pinned_test_exists() -> None:
    names = _test_names()
    missing = [row["pinned_by_test"] for row in _rows() if row["pinned_by_test"] not in names]
    assert not missing, f"pinned_by_test names that no test defines: {missing}"


def test_contract_page_names_every_header() -> None:
    text = CONTRACT.read_text(encoding="utf-8")
    missing = [row["header"] for row in _rows() if f"`{row['header']}`" not in text]
    assert not missing, f"headers missing from the contract page: {missing}"


def test_contract_page_lists_exactly_the_csrf_exemptions() -> None:
    text = CONTRACT.read_text(encoding="utf-8")
    documented = set(re.findall(r"^\| `(/api/[^`]+)` \|", text, re.M))
    assert documented == set(main._CSRF_EXEMPT_PATHS)


def test_contract_page_states_every_unsafe_method() -> None:
    text = CONTRACT.read_text(encoding="utf-8")
    for method in main._UNSAFE_METHODS:
        assert f"`{method}`" in text, method
