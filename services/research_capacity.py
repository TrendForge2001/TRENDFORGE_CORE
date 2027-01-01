"""Bound cloud preview work; accepted runs retain the complete universe."""

from core.deployment_role import on_render

CLOUD_MAX_CANDLE_ROWS = 150_000
CLOUD_STREAMED_CANDLE_ROWS = 1_500_000
CLOUD_BATCH_CANDLE_ROWS = 50_000
CLOUD_BATCH_SYMBOLS = 50
ESTIMATED_BARS = {"30d": 550, "45d": 825, "60d": 1100, "1y": 270, "2y": 540, "5y": 1350}


def estimated_rows(settings):
    from scanner.annual_exit_policy import AFFECTED
    from scanner.approved_strategies import active
    from scanner.expansion_setups import SETUPS
    from scanner.four_hour_volume import VOLUME_STRATEGIES
    from scanner.netvol_ema_rsi_pivot import LONG_STRATEGY_ID as NETVOL_LONG_ID
    from scanner.netvol_ema_rsi_pivot import STRATEGY_ID as NETVOL_ID
    from scanner.vwma_yearly import STRATEGY_ID as VWMA_YEARLY_ID
    from scanner.weekly_floor import STRATEGY_ID, local_now
    from services.research_history import expansion_fetch_days, fetch_days

    if settings.get("strategy_id") in VOLUME_STRATEGIES:
        return 85 * 25 + 150
    if settings.get("strategy_id") in SETUPS:
        return expansion_fetch_days(None, settings["period"])

    if settings.get("interval") == "1d" and active(settings.get("strategy_id")):
        # One completed bar per session. Calendar days bound special sessions
        # too, including the previous-year pivot seed outside the test window.
        return fetch_days(local_now(), settings["period"], "1d")
    if settings.get("strategy_id") in AFFECTED:
        return ESTIMATED_BARS["5y"] + (
            ESTIMATED_BARS[settings["period"]]
            if settings.get("mode") == "intraday"
            else 0
        )
    return ESTIMATED_BARS[
        "5y"
        if settings.get("strategy_id")
        in {STRATEGY_ID, VWMA_YEARLY_ID, NETVOL_ID, NETVOL_LONG_ID}
        else settings["period"]
    ]


def validate_backtest_capacity(settings, count):
    estimate = count * estimated_rows(settings)
    limit = (
        CLOUD_STREAMED_CANDLE_ROWS
        if settings.get("streamed_shared_account")
        else CLOUD_MAX_CANDLE_ROWS
    )
    if on_render() and estimate > limit:
        raise ValueError(
            "This full-list backtest exceeds this cloud service's compute limit. "
            "Run it in the PC workspace for the complete universe and "
            "its separate local report archive."
        )


class ResearchCapacityExceeded(RuntimeError):
    """Observed candle volume exceeded the admitted worker budget."""


def research_partitions(symbols, settings, strategies):
    """Independent stock/strategy portfolios; never aggregate their capital/P&L."""
    if not symbols or not strategies:
        raise ValueError("Choose stocks and strategies before starting research")
    size = len(symbols)
    if on_render():
        size = min(
            CLOUD_BATCH_SYMBOLS,
            # Reserve headroom for inclusive dates and warm-up candles.
            (CLOUD_BATCH_CANDLE_ROWS * 9 // 10)
            // max(estimated_rows(strategy) for strategy in strategies),
        )
    if not size or not strategies:
        raise ValueError("Choose stocks and strategies before starting research")
    partitions = [
        {"symbols": symbols[offset : offset + size], "settings": strategy}
        for strategy in strategies
        for offset in range(0, len(symbols), size)
    ]
    if len(partitions) > 256:
        raise ValueError(
            "Select fewer strategies: a campaign supports at most "
            "256 sequential batches"
        )
    return partitions
