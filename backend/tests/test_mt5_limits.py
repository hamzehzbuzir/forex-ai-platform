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
    *,
    maximum_open_trades: int = 1,
    risk_per_trade_percent: float = 0.25,
    maximum_daily_loss_percent: float = 2.0,
    ai_trading_enabled: bool = False,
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
            "maximum_open_trades": maximum_open_trades,
            "risk_per_trade_percent": risk_per_trade_percent,
            "maximum_daily_loss_percent": maximum_daily_loss_percent,
            "ai_trading_enabled": ai_trading_enabled,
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


def test_starter_can_choose_ten_simultaneous_open_trades(client):
    token = create_user_and_token(
        client,
        email="starter-ten-trades@example.com",
        plan="STARTER",
    )

    created = add_mt5_account(
        client,
        token,
        "210001",
        maximum_open_trades=10,
    )

    assert created.status_code == 201
    assert created.json()["maximum_open_trades"] == 10

    account_id = created.json()["id"]
    updated = client.patch(
        f"/api/v1/mt5-accounts/{account_id}",
        headers={"Authorization": f"Bearer {token}"},
        json={"maximum_open_trades": 7},
    )

    assert updated.status_code == 200
    assert updated.json()["maximum_open_trades"] == 7


def test_open_trade_limit_above_ten_is_rejected_for_every_plan(client):
    token = create_user_and_token(
        client,
        email="ultimate-eleven-trades@example.com",
        plan="ULTIMATE",
    )

    rejected = add_mt5_account(
        client,
        token,
        "220001",
        maximum_open_trades=11,
    )

    assert rejected.status_code == 422


def test_risk_limits_are_durable_and_validated(client):
    token = create_user_and_token(
        client,
        email="durable-risk@example.com",
        plan="STARTER",
    )
    created = add_mt5_account(
        client,
        token,
        "225001",
        risk_per_trade_percent=0.5,
        maximum_daily_loss_percent=3.5,
        ai_trading_enabled=True,
    )

    assert created.status_code == 201
    assert created.json()["risk_per_trade_percent"] == 0.5
    assert created.json()["maximum_daily_loss_percent"] == 3.5
    assert created.json()["ai_trading_enabled"] is True

    account_id = created.json()["id"]
    updated = client.patch(
        f"/api/v1/mt5-accounts/{account_id}",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "risk_per_trade_percent": 0.75,
            "maximum_daily_loss_percent": 4.0,
            "ai_trading_enabled": False,
        },
    )

    assert updated.status_code == 200
    assert updated.json()["risk_per_trade_percent"] == 0.75
    assert updated.json()["maximum_daily_loss_percent"] == 4.0
    assert updated.json()["ai_trading_enabled"] is False

    rejected = client.patch(
        f"/api/v1/mt5-accounts/{account_id}",
        headers={"Authorization": f"Bearer {token}"},
        json={"risk_per_trade_percent": 1.25},
    )
    assert rejected.status_code == 422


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
