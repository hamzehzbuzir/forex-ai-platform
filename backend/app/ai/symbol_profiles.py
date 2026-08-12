from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

InstrumentType = Literal[
    "FOREX",
    "METAL",
    "INDEX",
    "CRYPTO",
    "ENERGY",
    "OTHER",
]

SessionFilter = Literal[
    "ALL",
    "AUTO",
    "ASIA",
    "LONDON",
    "NEW_YORK",
    "LONDON_NEW_YORK",
]


@dataclass(frozen=True, slots=True)
class InstrumentProfile:
    instrument_type: InstrumentType
    low_atr_percent: float
    high_atr_percent: float
    maximum_spread_atr_ratio: float
    auto_session: SessionFilter


_KNOWN_CURRENCIES = {
    "USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD",
    "CNH", "CNY", "HKD", "SGD", "NOK", "SEK", "DKK", "PLN",
    "TRY", "ZAR", "MXN",
}

_CRYPTO_TOKENS = {
    "BTC", "ETH", "SOL", "XRP", "ADA", "DOGE", "LTC", "BCH",
    "DOT", "LINK", "AVAX", "BNB", "TRX", "ATOM",
}

_INDEX_TOKENS = {
    "US30", "DJ30", "DOW", "NAS100", "USTEC", "NASDAQ", "SPX500",
    "US500", "SP500", "GER40", "DE40", "DAX", "UK100", "FTSE",
    "FRA40", "CAC40", "JPN225", "JP225", "AUS200", "EU50",
}

_ENERGY_TOKENS = {
    "WTI", "BRENT", "UKOIL", "USOIL", "XTIUSD", "XBRUSD", "NGAS",
}


def _compact_symbol(symbol: str) -> str:
    return "".join(character for character in symbol.upper() if character.isalnum())


def _contains_forex_pair(compact: str) -> bool:
    for base in _KNOWN_CURRENCIES:
        for quote in _KNOWN_CURRENCIES:
            if base != quote and f"{base}{quote}" in compact:
                return True
    return False


def instrument_profile(symbol: str) -> InstrumentProfile:
    compact = _compact_symbol(symbol)

    if any(token in compact for token in ("XAU", "GOLD", "XAG", "SILVER")):
        return InstrumentProfile(
            instrument_type="METAL",
            low_atr_percent=0.04,
            high_atr_percent=1.20,
            maximum_spread_atr_ratio=0.12,
            auto_session="LONDON_NEW_YORK",
        )

    if any(token in compact for token in _CRYPTO_TOKENS):
        return InstrumentProfile(
            instrument_type="CRYPTO",
            low_atr_percent=0.12,
            high_atr_percent=5.00,
            maximum_spread_atr_ratio=0.22,
            auto_session="ALL",
        )

    if any(token in compact for token in _INDEX_TOKENS):
        return InstrumentProfile(
            instrument_type="INDEX",
            low_atr_percent=0.03,
            high_atr_percent=2.00,
            maximum_spread_atr_ratio=0.16,
            auto_session="LONDON_NEW_YORK",
        )

    if any(token in compact for token in _ENERGY_TOKENS):
        return InstrumentProfile(
            instrument_type="ENERGY",
            low_atr_percent=0.06,
            high_atr_percent=3.00,
            maximum_spread_atr_ratio=0.18,
            auto_session="NEW_YORK",
        )

    if _contains_forex_pair(compact):
        return InstrumentProfile(
            instrument_type="FOREX",
            low_atr_percent=0.015,
            high_atr_percent=0.65,
            maximum_spread_atr_ratio=0.13,
            auto_session="LONDON_NEW_YORK",
        )

    return InstrumentProfile(
        instrument_type="OTHER",
        low_atr_percent=0.02,
        high_atr_percent=3.00,
        maximum_spread_atr_ratio=0.18,
        auto_session="ALL",
    )


def session_allows(
    timestamp: datetime,
    requested_session: SessionFilter,
    profile: InstrumentProfile,
) -> tuple[bool, SessionFilter]:
    effective = profile.auto_session if requested_session == "AUTO" else requested_session
    if effective == "ALL":
        return True, effective

    hour = timestamp.astimezone(timezone.utc).hour
    allowed = False

    if effective == "ASIA":
        allowed = 0 <= hour < 9
    elif effective == "LONDON":
        allowed = 7 <= hour < 16
    elif effective == "NEW_YORK":
        allowed = 13 <= hour < 22
    elif effective == "LONDON_NEW_YORK":
        allowed = 7 <= hour < 22

    return allowed, effective
