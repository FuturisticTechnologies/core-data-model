"""Sign-in against the seeded local administrator."""
from __future__ import annotations

from app.core.config import get_settings
from fastapi.testclient import TestClient


def test_login_does_not_depend_on_the_case_of_the_email(client: TestClient) -> None:
    settings = get_settings()
    local, _, domain = settings.local_admin_email.partition("@")

    for typed in (
        settings.local_admin_email,
        settings.local_admin_email.upper(),
        f"{local.capitalize()}@{domain}",
    ):
        response = client.post(
            "/api/v1/auth/login",
            json={"email": typed, "password": settings.local_admin_password},
        )
        assert response.status_code == 200, (typed, response.text)


def test_login_with_a_differently_cased_email_still_checks_the_password(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": get_settings().local_admin_email.upper(),
            "password": "not-the-password",
        },
    )
    assert response.status_code == 401
