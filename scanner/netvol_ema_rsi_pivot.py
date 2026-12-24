"""Completed-bar, long-only EMA and signed-volume research signals."""

from indicators.approved_strategies import add_native
from indicators.monthly_fibonacci import attach_monthly_levels, monthly_levels
from indicators.yearly_fibonacci import annual_levels, attach_levels
from scanner.portfolio_policy import number
from scanner.weekly_floor import daily_history, local_now

MIN_PAPER_ENTRY = 100.0
PARTIAL_STOP_MULTIPLIER = 1.003

STRATEGY_ID = "tf_netvol_ema_rsi_pivot"
LONG_STRATEGY_ID = "tf_netvol_long_term"
STRATEGY_IDS = frozenset({STRATEGY_ID, LONG_STRATEGY_ID})


def parameters(strategy_id=STRATEGY_ID):
    if strategy_id not in STRATEGY_IDS:
        raise ValueError("Unknown Net Volume strategy")
    return (50, 100, "YEAR") if strategy_id == LONG_STRATEGY_ID else (20, 50, "MONTH")


def indicator_keys(strategy_id=STRATEGY_ID, *, yearly=False):
    fast, slow, period = parameters(strategy_id)
    if yearly:
        period = "YEAR"
    return (
        f"EMA_{fast}",
        f"EMA_{slow}",
        "RSI_WILDER_14",
        "RSI_SMA_5",
        "VOL_SMA_20_PREV",
        "NET_VOLUME",
        "NET_VOLUME_SUM_5",
        *(f"FIB_{period}_{key}" for key in ("S1", "S2", "S3", "P", "R1", "R2", "R3")),
    )


INDICATORS = indicator_keys()
LONG_INDICATORS = indicator_keys(LONG_STRATEGY_ID)


def prepare(frame, *, weekly, now, strategy_id=STRATEGY_ID, yearly=False):
    if yearly and not weekly:
        raise ValueError(
            "The core yearly Net Volume profile requires completed weekly signals"
        )
    daily = daily_history(frame, now=now)
    bars = daily
    if weekly:
        keys = daily.index.tz_localize(None).to_period("W-SUN")
        bars = (
            daily.groupby(keys)
            .agg(
                open=("open", "first"),
                high=("high", "max"),
                low=("low", "min"),
                close=("close", "last"),
                volume=("volume", "sum"),
            )
            .iloc[1:]
        )
        bars.index = bars.index.end_time.floor("s").tz_localize(daily.index.tz)
        bars = bars.loc[bars.index <= local_now(now)].copy()
    enriched = add_indicators(bars)
    return (
        attach_levels(enriched, annual_levels(daily))
        if yearly or parameters(strategy_id)[2] == "YEAR"
        else attach_monthly_levels(enriched, monthly_levels(daily))
    )


def add_indicators(bars):
    out = add_native(bars)
    for span in (20, 50, 100):
        out[f"EMA_{span}"] = out.close.ewm(
            span=span, adjust=False, min_periods=span
        ).mean()
    out["RSI_SMA_5"] = out.RSI_WILDER_14.rolling(5).mean()
    out["NET_VOLUME"] = out.volume * (
        (out.close > out.open).astype(int) - (out.close < out.open).astype(int)
    )
    out["NET_VOLUME_SUM_5"] = out.NET_VOLUME.rolling(5).sum()
    return out


def signal(frame, *, weekly, tick, strategy_id=STRATEGY_ID, yearly=False):
    if len(frame) < 2:
        raise ValueError("Insufficient completed signal bars")
    return signal_rows(
        frame.iloc[-2],
        frame.iloc[-1],
        weekly=weekly,
        tick=tick,
        strategy_id=strategy_id,
        yearly=yearly,
    )


def signal_rows(
    previous,
    row,
    *,
    weekly,
    tick,
    strategy_id=STRATEGY_ID,
    legacy_yearly=False,
    legacy_stop=False,
    yearly=False,
):
    from scanner.approved_strategies import tick_price

    fast_span, slow_span, period = parameters(strategy_id)
    if yearly and not weekly:
        raise ValueError("Yearly core signals require weekly candles")
    if legacy_yearly or yearly:
        period = "YEAR"
    keys = tuple(
        name.replace("FIB_MONTH_", "FIB_YEAR_") if legacy_yearly or yearly else name
        for name in indicator_keys(strategy_id)
    )
    values = {
        name: number(row.get(name))
        for name in (*keys, "open", "close", "low", "volume")
    }
    fast, slow, close, rsi, baseline = (
        values[k]
        for k in (
            f"EMA_{fast_span}",
            f"EMA_{slow_span}",
            "close",
            "RSI_WILDER_14",
            "VOL_SMA_20_PREV",
        )
    )
    prior_close, prior_rsi = (
        number(previous["close"]),
        number(previous["RSI_WILDER_14"]),
    )
    average_rsi = values["RSI_SMA_5"]
    net, flow = values["NET_VOLUME"], values["NET_VOLUME_SUM_5"]
    pivots = {
        key: values[f"FIB_{period}_{key}"]
        for key in ("S1", "S2", "S3", "P", "R1", "R2", "R3")
    }
    touched = [
        level
        for level in (pivots["S1"], pivots["P"], pivots["R1"])
        if level is not None
        and 0 < level < close
        and (prior_close <= level or values["low"] <= level)
    ]
    targets = [
        tick_price(level, tick, True)
        for level in (pivots["R1"], pivots["R2"], pivots["R3"])
        if level is not None and level > close
    ]
    if legacy_stop:
        supports = [
            level
            for level in (slow, *pivots.values())
            if level is not None and 0 < level < close
        ]
        stop = tick_price(max(supports) - tick, tick, False) if supports else None
        if weekly:
            low = values["low"]
            stop = (
                tick_price(min(low - 0.05, slow), tick, False)
                if low is not None and slow is not None
                else None
            )
    else:
        # Never substitute a nearer EMA, P, S1 or resistance to pass headroom.
        stop, stop_name = None, None
        for key in ("S2", "S3"):
            reference = pivots[key]
            if reference is None or not 0 < reference < close:
                continue
            candidate = tick_price(reference - tick, tick, False)
            if 0 < candidate < close:
                stop, stop_name = candidate, key
                break
    risk = close - stop if stop is not None and 0 < stop < close else None
    room = (targets[0] - close) / risk if targets and risk else None
    checks = {
        "native_indicator_warmup": None
        not in (fast, slow, rsi, average_rsi, baseline, net, flow),
        "ema_trend_and_extension": None not in (fast, slow)
        and close > fast > slow > 0
        and close <= fast * (1.12 if weekly else 1.08),
        "rsi_momentum": rsi is not None
        and 50 < rsi < 70
        and (
            (prior_rsi is not None and rsi > prior_rsi)
            or (average_rsi is not None and rsi > average_rsi)
        ),
        "buying_volume": baseline is not None
        and baseline > 0
        and net is not None
        and net > 1.2 * baseline
        and flow is not None
        and flow > 0,
        "pivot_reclaim": bool(touched),
        "headroom_to_first_target": room is not None and room >= 1.5,
    }
    distribution = distribution_exit(row, strategy_id=strategy_id)
    accepted = all(checks.values())
    plan = {}
    if accepted:
        targets = sorted(set(targets))[:2]
        plan = {
            "entry": close,
            "stoploss": stop,
            "target2": targets[-1],
            "partial_target": targets[0] if len(targets) == 2 else None,
            "risk_per_share": risk,
            "sizing_distance": max(risk, close * 0.035),
            "reward_risk": room,
            "entry_pivot": max(touched),
            "pivot_levels": pivots,
            **({"stop_reference_name": stop_name} if not legacy_stop else {}),
        }
    label = "BUY" if accepted else "EXIT" if distribution else "WAIT"
    score = round(100 * sum(checks.values()) / len(checks), 2)
    return {
        "signal": label,
        "score": score,
        "confidence": score,
        "trigger": f"Heavy selling volume below EMA{fast_span}"
        if distribution
        else label,
        "risk": plan,
        "entry_plan": plan,
        "evidence": checks,
        "indicators": values,
        "signal_semantics": "Long entry or exit only",
    }


def distribution_exit(row, *, strategy_id=STRATEGY_ID):
    fast, close, opening, volume, baseline = (
        number(row.get(key))
        for key in (
            f"EMA_{parameters(strategy_id)[0]}",
            "close",
            "open",
            "volume",
            "VOL_SMA_20_PREV",
        )
    )
    net = number(row.get("NET_VOLUME"))
    selling = (
        net
        if net is not None
        else -volume
        if None not in (close, opening, volume) and close < opening
        else 0
    )
    return (
        None not in (fast, close, baseline)
        and close < fast
        and baseline > 0
        and selling < -1.2 * baseline
    )


def fill_plan(plan, fill, fast, *, weekly):
    if not plan or number(fill) is None or number(fast) is None:
        return {}
    first = plan["partial_target"] or plan["target2"]
    extension = 1.12 if weekly else 1.08
    if not max(plan["entry_pivot"], fast) < fill < first or fill > fast * extension:
        return {}
    risk = fill - plan["stoploss"]
    if risk <= 0 or (first - fill) / risk < 1.5:
        return {}
    if weekly and not (0.93 * fill - 1e-8 <= plan["stoploss"] <= 0.96 * fill + 1e-8):
        return {}
    return {
        **plan,
        "entry": fill,
        "risk_per_share": risk,
        "sizing_distance": risk if weekly else max(risk, fill * 0.035),
        "reward_risk": (first - fill) / risk,
        "risk_reward": f"1:{(first - fill) / risk:.2f}",
    }
