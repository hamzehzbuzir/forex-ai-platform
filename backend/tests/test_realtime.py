from app.api.routes.realtime import _topics_for_change


def test_realtime_topics_are_scoped_to_changed_data():
    baseline = ("a", 1, "p", 2, "d", 3, "s", 4, "l")

    account_change = ("b", *baseline[1:])
    assert _topics_for_change(baseline, account_change) == ["accounts"]

    position_change = (
        baseline[0],
        2,
        "p2",
        *baseline[3:],
    )
    assert _topics_for_change(baseline, position_change) == [
        "accounts",
        "positions",
    ]

    deal_change = (*baseline[:3], 3, "d2", *baseline[5:])
    assert _topics_for_change(baseline, deal_change) == [
        "trades",
        "analytics",
    ]

    decision_change = (*baseline[:5], 4, "s2", *baseline[7:])
    assert _topics_for_change(baseline, decision_change) == [
        "signals",
        "analytics",
    ]


def test_realtime_topics_ignore_unchanged_markers():
    markers = ("a", 1, "p", 2, "d", 3, "s", 4, "l")
    assert _topics_for_change(markers, markers) == []
