"""Login must not leak whether an email address is registered.

Asserting on wall-clock timing would be flaky under CI load, so these tests
pin the mechanism instead: the unknown-email branch has to spend the same
password-verification work as the wrong-password branch.
"""

from app.services import auth_service


def _login(client, email: str, password: str = "DefinitelyWrong1"):
    return client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )


def _register(client, email: str) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Timing User",
            "email": email,
            "password": "StrongPass1",
        },
    )
    assert response.status_code == 201


def test_unknown_email_still_spends_verification_time(
    client,
    monkeypatch,
):
    calls: list[int] = []

    monkeypatch.setattr(
        auth_service,
        "spend_password_verification_time",
        lambda: calls.append(1),
    )

    response = _login(client, "no-such-user@example.com")

    assert response.status_code == 401
    # Skipping this is what made the route a user-enumeration oracle.
    assert calls == [1]


def test_unknown_and_wrong_password_are_indistinguishable(client):
    _register(client, "timing-known@example.com")

    known = _login(client, "timing-known@example.com")
    unknown = _login(client, "timing-unknown@example.com")

    assert known.status_code == unknown.status_code == 401
    # The body must not hint at which address exists either.
    assert known.json() == unknown.json()


def test_login_succeeds_with_correct_credentials(client):
    _register(client, "timing-valid@example.com")

    response = _login(
        client,
        "timing-valid@example.com",
        password="StrongPass1",
    )

    assert response.status_code == 200
    assert response.json()["user"]["email"] == (
        "timing-valid@example.com"
    )


def test_password_verification_equalizer_is_safe_to_call():
    from app.core.security import (
        spend_password_verification_time,
    )

    # Must never raise, and must stay cheap enough to call per failed login.
    spend_password_verification_time()
    spend_password_verification_time()
