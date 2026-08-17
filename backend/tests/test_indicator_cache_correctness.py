"""Regression coverage for the id()-keyed indicator memoization cache.

Background: the cache in ai_trading_engine/indicators/technical.py keys
entries on id(series_or_df). id() is a memory address, not a stable
identity - once the source object is garbage-collected, Python is free to
hand that same address to an unrelated object, which used to make a stale
cached indicator value leak into a completely different series (observed
as test_rsi_is_neutral_on_a_flat_series returning 100.0 instead of 50.0
when the full suite ran, despite passing in isolation).
"""

import gc

import numpy as np
import pandas as pd
import pytest

from ai_trading_engine.indicators.technical import (
    _INDICATOR_CACHE,
    _INDICATOR_CACHE_KEEPALIVE,
    clear_indicator_cache,
    rsi,
)


def test_cached_entry_keeps_its_source_series_alive():
    clear_indicator_cache()
    series = pd.Series([100.0] * 40)
    rsi(series)

    assert id(series) in _INDICATOR_CACHE_KEEPALIVE
    assert _INDICATOR_CACHE_KEEPALIVE[id(series)] is series


def test_clear_indicator_cache_releases_keepalive_references():
    clear_indicator_cache()
    series = pd.Series([100.0] * 40)
    rsi(series)
    assert _INDICATOR_CACHE_KEEPALIVE

    clear_indicator_cache()

    assert _INDICATOR_CACHE == {}
    assert _INDICATOR_CACHE_KEEPALIVE == {}


def test_id_reuse_after_gc_does_not_corrupt_cached_result():
    """A cached series' address must never be recyclable while its entry
    (and keepalive reference) still exists - that guarantee is what
    prevents the original cross-series corruption.
    """
    clear_indicator_cache()

    def cache_pure_advance_and_get_id() -> int:
        pure_advance = pd.Series(np.arange(1.0, 41.0))
        rsi(pure_advance)
        return id(pure_advance)

    stale_id = cache_pure_advance_and_get_id()
    gc.collect()

    # Churn the allocator with same-shape objects - this is what reliably
    # recycled the freed address in the original failing run.
    reused_ids = {id(pd.Series([100.0] * 40)) for _ in range(500)}

    assert stale_id not in reused_ids, "keepalive reference failed to pin the cached series"

    flat_series = pd.Series([100.0] * 40)
    assert rsi(flat_series).iloc[-1] == pytest.approx(50.0)
