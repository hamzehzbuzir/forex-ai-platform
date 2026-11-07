def register_user(
    client,
    *,
    email: str = "user@example.com",
):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPass1",
        },
    )
    assert response.status_code == 201
    return response.json()


def test_register_login_and_me(client):
    registration = register_user(client)
    access_token = registration["tokens"][
        "access_token"
    ]

    response = client.get(
        "/api/v1/users/me",
        headers={
            "Authorization": (
                f"Bearer {access_token}"
            )
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == "user@example.com"
    assert body["account_limit"] == 1

    login_response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "user@example.com",
            "password": "StrongPass1",
        },
    )

    assert login_response.status_code == 200
    assert (
        login_response.json()["user"]["plan"]
        == "STARTER"
    )


def test_duplicate_email_is_rejected(client):
    register_user(
        client,
        email="duplicate@example.com",
    )

    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Second User",
            "email": "duplicate@example.com",
            "password": "StrongPass1",
        },
    )

    assert response.status_code == 409


def test_public_registration_cannot_self_assign_a_paid_plan(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Paid Plan Attacker",
            "email": "paid-plan@example.com",
            "password": "StrongPass1",
            "plan": "ULTIMATE",
        },
    )

    assert response.status_code == 422


def test_refresh_token_rotation(client):
    registration = register_user(
        client,
        email="refresh@example.com",
    )

    old_refresh_token = registration["tokens"][
        "refresh_token"
    ]

    response = client.post(
        "/api/v1/auth/refresh",
        json={
            "refresh_token": old_refresh_token
        },
    )

    assert response.status_code == 200
    new_refresh_token = response.json()["tokens"][
        "refresh_token"
    ]
    assert new_refresh_token != old_refresh_token

    replay = client.post(
        "/api/v1/auth/refresh",
        json={
            "refresh_token": old_refresh_token
        },
    )

    assert replay.status_code == 401


def test_refresh_token_cookie_is_http_only_and_rotates(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Cookie User",
            "email": "cookie@example.com",
            "password": "StrongPass1",
        },
    )

    assert response.status_code == 201
    set_cookie = response.headers["set-cookie"].lower()
    assert "forexai_refresh=" in set_cookie
    assert "httponly" in set_cookie
    assert "path=/api/v1/auth" in set_cookie

    refreshed = client.post(
        "/api/v1/auth/refresh",
        json={},
    )

    assert refreshed.status_code == 200
    assert "forexai_refresh=" in refreshed.headers["set-cookie"].lower()


# ---------------------------------------------------------------------
# POST /auth/token is the Swagger form login. It returns the raw refresh
# token in JSON, so it only exists where the docs and JS-readable refresh
# tokens do: not in production, and not when EXPOSE_REFRESH_TOKEN is off.
# ---------------------------------------------------------------------


def _swagger_login(client, email: str):
    return client.post(
        "/api/v1/auth/token",
        data={"username": email, "password": "StrongPass1"},
    )


def test_swagger_token_login_works_in_development(client):
    register_user(client, email="swagger-dev@example.com")

    response = _swagger_login(client, "swagger-dev@example.com")

    assert response.status_code == 200
    assert response.json()["access_token"]


def _with_settings(monkeypatch, **overrides):
    from app.api.routes import auth as auth_routes

    monkeypatch.setattr(
        auth_routes,
        "settings",
        auth_routes.settings.model_copy(update=overrides),
    )


def test_swagger_token_login_is_404_in_production(client, monkeypatch):
    register_user(client, email="swagger-prod@example.com")
    _with_settings(monkeypatch, app_env="production", expose_refresh_token=False)

    response = _swagger_login(client, "swagger-prod@example.com")

    assert response.status_code == 404
    assert "refresh_token" not in response.text


def test_swagger_token_login_is_404_when_refresh_tokens_are_hidden(
    client, monkeypatch
):
    register_user(client, email="swagger-hidden@example.com")
    _with_settings(monkeypatch, expose_refresh_token=False)

    response = _swagger_login(client, "swagger-hidden@example.com")

    assert response.status_code == 404
    assert "refresh_token" not in response.text


def test_disabled_swagger_token_login_is_404_whatever_the_body(client, monkeypatch):
    # The gate runs before the form is read: no 422 hinting the route exists.
    _with_settings(monkeypatch, app_env="production", expose_refresh_token=False)

    assert client.post("/api/v1/auth/token").status_code == 404


def test_regular_login_still_works_when_swagger_login_is_off(client, monkeypatch):
    register_user(client, email="regular-login@example.com")
    _with_settings(monkeypatch, expose_refresh_token=False)

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "regular-login@example.com", "password": "StrongPass1"},
    )

    assert response.status_code == 200
    assert response.json()["tokens"]["refresh_token"] is None
