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
