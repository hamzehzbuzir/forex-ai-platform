import pytest

from app.services.lot_sizing import dynamic_max_lot


@pytest.mark.parametrize(
    ("balance", "expected_max_lot"),
    [
        (0.0, 0.01),
        (199.99, 0.01),
        (200.0, 0.01),
        (1_999.99, 0.01),
        (2_000.0, 0.02),
        (3_999.99, 0.02),
        (4_000.0, 0.03),
        (5_999.99, 0.03),
        (6_000.0, 0.05),
        (7_999.99, 0.05),
        (8_000.0, 0.05),
        (50_000.0, 0.05),
    ],
)
def test_dynamic_max_lot_tiers(balance, expected_max_lot):
    assert dynamic_max_lot(balance) == pytest.approx(expected_max_lot)


def test_dynamic_max_lot_never_extrapolates_above_top_tier():
    # Balances far above the configured table stay capped at the top
    # tier's ceiling rather than scaling further, until a higher tier is
    # added deliberately.
    assert dynamic_max_lot(1_000_000.0) == pytest.approx(0.05)
