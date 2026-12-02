"""CSRF and security headers over HTTP (SNOV-361).

``test_security_contract.py`` checks the CSRF constants. These tests send real
requests through the middleware, with ``APP_ENV`` set to production, so they
prove the rules are enforced, not just declared. Every request is chosen so it
is rejected or handled before any database query, so the pack still runs
without a database.
"""
from __future__ import annotations

from collections.abc import Iterator

import pytest
from app import main
from fastapi.testclient import TestClient

PROTECTED_PATH = "/api/v1/employees"
CSRF_DETAIL = "CSRF token missing or invalid"


@pytest.fixture
def production(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # The client is shared across the session, so cookies from one test must not
    # leak into the next. Each test starts and ends with an empty jar.
    client.cookies.clear()
    monkeypatch.setattr(main.settings, "app_env", "production")
    yield
    client.cookies.clear()


def _is_csrf_block(response) -> bool:  # type: ignore[no-untyped-def]
    return response.status_code == 403 and response.json().get("detail") == CSRF_DETAIL


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_unsafe_methods_without_a_token_are_rejected(
    client: TestClient, production: None, method: str
) -> None:
    response = client.request(method, PROTECTED_PATH, json={})
    assert _is_csrf_block(response), response.text


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
def test_safe_methods_are_not_csrf_checked(
    client: TestClient, production: None, method: str
) -> None:
    response = client.request(method, PROTECTED_PATH)
    assert not _is_csrf_block(response)


def test_matching_cookie_and_header_pass_the_check(
    client: TestClient, production: None
) -> None:
    client.cookies.set("csrf_token", "abc123")
    response = client.post(
        "/api/v1/not-a-real-route",
        headers={"X-CSRF-Token": "abc123"},
    )
    # Past the CSRF check, the unknown route is simply not found.
    assert response.status_code == 404


def test_cookie_without_a_matching_header_is_rejected(
    client: TestClient, production: None
) -> None:
    client.cookies.set("csrf_token", "abc123")
    response = client.post(PROTECTED_PATH, json={}, headers={"X-CSRF-Token": "wrong"})
    assert _is_csrf_block(response)


def test_header_without_a_cookie_is_rejected(client: TestClient, production: None) -> None:
    response = client.post(PROTECTED_PATH, json={}, headers={"X-CSRF-Token": "abc123"})
    assert _is_csrf_block(response)


def test_bearer_requests_skip_the_csrf_check(client: TestClient, production: None) -> None:
    response = client.post(
        PROTECTED_PATH,
        json={},
        headers={"Authorization": "Bearer not-a-real-token"},
    )
    assert not _is_csrf_block(response)


def test_csrf_bootstrap_endpoint_is_exempt(client: TestClient, production: None) -> None:
    # The issuing route is GET-only, so a POST reaches routing and gets 405,
    # which proves it was not stopped by the CSRF check.
    response = client.post("/api/v1/auth/csrf")
    assert response.status_code == 405


def test_login_endpoint_is_exempt(client: TestClient, production: None) -> None:
    # An empty body fails validation before any database work.
    response = client.post("/api/v1/auth/login", json={})
    assert response.status_code == 422


def test_csrf_403_carries_security_headers_over_http(
    client: TestClient, production: None
) -> None:
    response = client.post(PROTECTED_PATH, json={})
    assert response.status_code == 403
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"
    assert response.headers["x-request-id"]


def test_csrf_is_not_enforced_outside_production(client: TestClient) -> None:
    response = client.post(PROTECTED_PATH, json={})
    assert not _is_csrf_block(response)
