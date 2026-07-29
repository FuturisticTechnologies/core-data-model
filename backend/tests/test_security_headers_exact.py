"""Exact security header values (SNOV-361).

``test_security_contract.py`` checks the properties of each header. This file
pins the exact string of every header, so a value that is tightened or loosened
in a refactor fails by name. It runs at function level, with no database.
"""
from __future__ import annotations

import pytest
from app import main
from starlette.responses import Response

EXPECTED_CSP = (
    "default-src 'self'; "
    "img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "connect-src 'self' http://localhost:4200 http://127.0.0.1:4200; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

EXPECTED_ALWAYS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
    "cross-origin-opener-policy": "same-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
    "content-security-policy": EXPECTED_CSP,
}

EXPECTED_HSTS = "max-age=31536000; includeSubDomains"


def _headers(env: str) -> dict[str, str]:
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


@pytest.mark.parametrize(("header", "value"), sorted(EXPECTED_ALWAYS.items()))
def test_every_header_has_its_exact_value(header: str, value: str) -> None:
    assert _headers("development")[header] == value


@pytest.mark.parametrize("env", ["development", "test", "staging"])
def test_no_unlisted_headers_outside_production(env: str) -> None:
    assert set(_headers(env)) == set(EXPECTED_ALWAYS)


def test_hsts_is_sent_only_in_production() -> None:
    assert "strict-transport-security" not in _headers("development")
    assert _headers("production")["strict-transport-security"] == EXPECTED_HSTS


def test_production_headers_are_the_always_on_set_plus_hsts() -> None:
    assert set(_headers("production")) == set(EXPECTED_ALWAYS) | {"strict-transport-security"}


def test_csp_directive_set_is_exact() -> None:
    runtime_csp = _headers("development")["content-security-policy"]
    directives = {part.split(" ", 1)[0] for part in runtime_csp.split("; ")}
    assert directives == {
        "default-src",
        "img-src",
        "style-src",
        "script-src",
        "connect-src",
        "frame-ancestors",
        "base-uri",
        "form-action",
    }
