import pandas as pd

from scanner.four_hour_volume import breakout, next_candle_plan, opening_blocks


def test_only_complete_opening_blocks_can_signal_next_candle():
    sessions = pd.bdate_range("2026-11-30", periods=21, tz="Asia/Kolkata")
    dates = [
        stamp + pd.Timedelta(hours=9, minutes=15 + 15 * slot)
        for stamp in sessions
        for slot in range(25)
    ]
    bars = pd.DataFrame(
        {"open": 99, "high": 100, "low": 98, "close": 99, "volume": 100},
        index=dates,
    )
    last = sessions[-1]
    start = last + pd.Timedelta(hours=9, minutes=15)
    next_bar = last + pd.Timedelta(hours=13, minutes=15)
    bars.loc[start:next_bar, "volume"] = 200
    bars.loc[next_bar - pd.Timedelta(minutes=15), ["close", "high"]] = [101, 102]
    pivots = {"P": 100, "R1": 107}

    assert (
        breakout(opening_blocks(bars, next_bar - pd.Timedelta(seconds=1)), pivots)
        is None
    )
    assert breakout(opening_blocks(bars.drop(start), next_bar), pivots) is None
    signal = breakout(opening_blocks(bars, next_bar), pivots)
    assert signal["volume_multiple"] == 2
    assert next_candle_plan(signal, 101, next_bar) == {
        "entry": 101,
        "stoploss": 99.95,
        "target2": 107,
    }
    assert not next_candle_plan(signal, 104, next_bar)
    assert not next_candle_plan(signal, 101, next_bar + pd.Timedelta(days=1))


def test_paper_poll_submits_once_with_fresh_pivot_bracket(monkeypatch):
    from threading import RLock
    from types import SimpleNamespace as NS

    from api import workbench_router
    from scanner.four_hour_volume import STRATEGY_ID
    from services import four_hour_paper

    now = pd.Timestamp("2026-12-30 13:16", tz="Asia/Kolkata").to_pydatetime()
    members = [{"symbol": f"TEST{i}"} for i in range(50)]
    monkeypatch.setattr(
        workbench_router,
        "_stock_list_catalog",
        lambda: NS(load=lambda _: {"members": members}),
    )
    rows = [
        {
            "symbol": "TEST0",
            "status": "match",
            "metric": 2,
            "signal": {
                "signal_at": now.replace(hour=9, minute=15).isoformat(),
                "pivots": [100, 107],
                "entry_pivot": 100,
            },
        }
    ]
    monkeypatch.setattr(
        four_hour_paper, "run_volume_scan", lambda *a, **kw: {"rows": rows}
    )
    saved = {}

    def claim(key, kind, payload):
        assert key not in saved
        saved[key] = payload
        return True

    def process(payload, **kwargs):
        (candidate,) = payload["execution_top_picks"]
        assert kwargs["admission_guard"](candidate)
        assert candidate["signal"]["target2"] == 107
        assert candidate["signal"]["stoploss"] == 99.95
        return {"opened": [candidate]}

    automation = NS(
        _control=RLock(),
        _now=lambda: now,
        _enabled=True,
        _stopping=False,
        _strategy_ids=[STRATEGY_ID],
        _generation=1,
        _blockers=lambda: [],
        repository=NS(
            load_state=saved.get,
            claim_state=claim,
            save_state=lambda key, _, payload: saved.update({key: payload}),
        ),
        scanner=None,
        quotes=NS(
            max_age_seconds=20,
            prices_with_failures=lambda *a, **kw: (
                {"NSE:TEST0": {"last_price": 101, "timestamp": now.isoformat()}},
                {},
            ),
        ),
        bridge=NS(paper_auto_entry=NS(process_scan=process)),
    )
    assert four_hour_paper.run(automation, 1, now)["opened"] == 1
    assert (
        four_hour_paper.run(automation, 1, now)["status"]
        == "four_hour_session_processed"
    )


def test_volume_thresholds_share_background_job(monkeypatch):
    from threading import Event

    from services import volume_breakout_scan as scan

    entered, finish = Event(), Event()
    calls = []

    def run(*args, **kwargs):
        calls.append(1)
        entered.set()
        assert finish.wait(5)
        return {"rows": [{"symbol": "TEST", "status": "match", "metric": 2.5}]}

    monkeypatch.setattr(scan, "run_volume_scan", run)
    job = scan.VolumeScanJob(lambda: None, lambda: ["TEST"])
    two = {"id": "two", "volumeMultiple": 2}
    three = {"id": "three", "volumeMultiple": 3}
    now = pd.Timestamp("2026-12-30 13:16", tz="Asia/Kolkata").to_pydatetime()
    assert job.start(two, now=now)["status"] == "running"
    assert entered.wait(5)
    assert job.start(three, now=now)["status"] == "running"
    finish.set()
    from time import monotonic, sleep

    deadline = monotonic() + 5
    while job.status(two)["status"] == "running" and monotonic() < deadline:
        sleep(0.01)
    assert job.status(two)["result"]["rows"][0]["status"] == "match"
    assert job.status(three)["result"]["rows"][0]["status"] == "no_match"
    assert calls == [1]


def test_total_market_job_keeps_every_chunk(monkeypatch):
    from services import volume_breakout_scan as scan

    symbols = [f"STOCK{i}" for i in range(750)]
    chunks = []

    def run(definition, batch, technical, *, now):
        chunks.append(len(batch))
        return {"rows": [{"symbol": symbol, "status": "no_match"} for symbol in batch]}

    monkeypatch.setattr(scan, "run_volume_scan", run)
    job = scan.VolumeScanJob(lambda: None, lambda: symbols)
    job._run(None)
    result = job.status({"id": "test", "volumeMultiple": 2})
    assert chunks == [10] * 75
    assert [row["symbol"] for row in result["result"]["rows"]] == symbols


def test_backtest_volume_thresholds_replay_same_next_open_and_exports():
    from backtest.four_hour_volume_engine import (
        FourHourVolumeBacktestEngine,
        VOLUME_STRATEGIES,
    )
    from services.research_report import build_report

    bars = pd.DataFrame(
        {
            "open": [99, 100, 101, 105],
            "high": [100, 102, 108, 108],
            "low": [98, 99, 100.5, 104],
            "close": [99, 101, 107, 106],
            "volume": 100,
            "volume_multiple": [None, 2.5, None, None],
            "entry_pivot": [None, 100, None, None],
            "P": 100,
            "R1": 107,
        },
        index=pd.date_range(
            "2026-12-30 12:45", periods=4, freq="15min", tz="Asia/Kolkata"
        ),
    )
    for key, threshold in VOLUME_STRATEGIES.items():
        result = FourHourVolumeBacktestEngine().run(
            {"TEST": bars},
            strategy_id=key,
            mode="swing",
            interval="15m",
            cost_bps=0,
            slippage_bps=0,
            max_positions=2,
        )
        result.update(
            status="completed",
            run_id=key,
            strategy_id=key,
            mode="swing",
            period="30d",
            interval="15m",
            parameters={
                "deployment_limit": 100000,
                "cash_reserve": 0,
                "max_positions": 2,
            },
        )
        report = build_report(result, kind="backtest", historical=True)
        assert report["metrics"]["total_trades"] == (1 if threshold == 2 else 0)
        if threshold == 2:
            assert result["trades"][0]["entry_at"].endswith("13:15:00+05:30")
            assert result["trades"][0]["exit_price"] == 107
        assert report["xlsx_base64"]


def test_new_backtest_settings_reject_legacy_strategies():
    import pytest

    from scanner.four_hour_volume import VOLUME_STRATEGIES
    from scanner.strategy_horizons import volume_backtest_settings

    for key in VOLUME_STRATEGIES:
        settings = volume_backtest_settings("short_term", key)
        assert settings["period"] == "30d"
        assert settings["interval"] == "15m"
    with pytest.raises(ValueError, match="four-hour"):
        volume_backtest_settings("long_term", "tf_long_ema100_200")
    with pytest.raises(ValueError, match="four-hour"):
        volume_backtest_settings("short_term", "tf_four_hour_volume_breakout_3x")
