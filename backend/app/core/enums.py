from enum import StrEnum


class UserRole(StrEnum):
    USER = "USER"
    ADMIN = "ADMIN"


class UserStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    EXPIRED = "EXPIRED"


class SubscriptionPlan(StrEnum):
    STARTER = "STARTER"
    PRO = "PRO"
    ULTIMATE = "ULTIMATE"


class TradingMode(StrEnum):
    DEMO = "DEMO"
    LIVE = "LIVE"


class ConnectionStatus(StrEnum):
    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"


ACCOUNT_LIMITS: dict[SubscriptionPlan, int] = {
    SubscriptionPlan.STARTER: 1,
    SubscriptionPlan.PRO: 2,
    SubscriptionPlan.ULTIMATE: 5,
}
