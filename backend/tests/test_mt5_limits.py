import sqlite3

from tests.conftest import TEST_DB


def create_user_and_token(
    client,
    *,
    email: str,
    plan: str,
) -> str:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "MT5 User",
            "email": email,
            "password": "StrongPass1",
        },
    )
    assert response.status_code == 201

    if plan != "STARTER":
        user_id = response.json()["user"]["id"]
        with sqlite3.connect(TEST_DB) as connection:
            connection.execute(
                "UPDATE users SET plan = ? WHERE id IN (?, ?)",
                (plan, user_id, user_id.replace("-", "")),
            )
            connection.commit()

    return response.json()["tokens"][
        "access_token"
    ]


def add_mt5_account(
    client,
    token: str,
    number: str,
):
    return client.post(
        "/api/v1/mt5-accounts",
        headers={
            "Authorization": f"Bearer {token}"
        },
        json={
            "account_name": f"Account {number}",
            "broker_name": "Demo Broker",
            "server_name": "Demo-Server",
            "account_number": number,
            "trading_mode": "DEMO",
            "trading_password": "not-stored",
        },
    )


def test_starter_limit_is_one(client):
    token = create_user_and_token(
        client,
        email="starter@example.com",
        plan="STARTER",
    )

    first = add_mt5_account(
        client,
        token,
        "100001",
    )
    assert first.status_code == 201

    second = add_mt5_account(
        client,
        token,
        "100002",
    )
    assert second.status_code == 403


def test_pro_limit_is_two(client):
    token = create_user_and_token(
        client,
        email="pro@example.com",
        plan="PRO",
    )

    assert (
        add_mt5_account(
            client,
            token,
            "200001",
        ).status_code
        == 201
    )
    assert (
        add_mt5_account(
            client,
            token,
            "200002",
        ).status_code
        == 201
    )
    assert (
        add_mt5_account(
            client,
            token,
            "200003",
        ).status_code
        == 403
    )


def test_user_data_isolation(client):
    token_a = create_user_and_token(
        client,
        email="isolated-a@example.com",
        plan="PRO",
    )
    token_b = create_user_and_token(
        client,
        email="isolated-b@example.com",
        plan="PRO",
    )

    created = add_mt5_account(
        client,
        token_a,
        "300001",
    )
    assert created.status_code == 201

    response_b = client.get(
        "/api/v1/mt5-accounts",
        headers={
            "Authorization": f"Bearer {token_b}"
        },
    )

    assert response_b.status_code == 200
    assert response_b.json()["accounts"] == []
