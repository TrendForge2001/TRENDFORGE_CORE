# Five-strategy loss-control review

Source: owner's Gemini narrative supplied 30 November 2026. The five underlying
NIFTY 50 exports and daily price paths were not attached to this request. Its
totals, Sharpe ratios, proposed fivefold scaling and claimed fee savings are
unverified. The initial review used a strategy-v12 checkout; this deployment
integrates the loss controls with the current strategy-v16 production source.

## Default independent research backtests

The current approved engine confirms that the three long swing strategies size
from conditional stop references without placing resting price stops. The new
profile `nifty50-swing-loss-controls-v1` now applies automatically to independent
historical runs for the three affected swing strategies. Both single-stock and
shared-portfolio adapters enable it. An explicit `loss_control_profile=None`
on the Python engine API reproduces the old baseline. Paper-admission-policy
runs select their existing policy instead; the profile is recorded in metrics
and portfolio report parameters.

Explicit usage is also supported:

```python
from backtest.approved_strategy_engine import ApprovedStrategyBacktestEngine
from backtest.swing_loss_controls import PROFILE

result = ApprovedStrategyBacktestEngine().run(
    frames, strategy_id="tf_swing_ema20_50_rsi_volume",
    mode="swing", interval="1d", loss_control_profile=PROFILE,
)
```

- Supports EMA20/50 swing, VWMA9/26 swing and EMA20/50 bullish pivot only.
- Rejects actual-fill structural stop distances below 2%.
- Uses at least 3.5% of entry as the sizing distance without widening the stop.
- Includes modeled stop slippage and entry/exit fees in sizing risk.
- Keeps account risk at 0.5% of opening marked equity and caps a position's
  entry cash budget at one-third of that equity, including the entry fee.
  A larger research risk override is capped at 0.5% for this profile; a smaller
  override is respected. Effective risk is recorded separately in reports.
- Activates a resting protective stop, including on the entry candle. A gap
  through the stop fills at the adverse open, followed by slippage; it does not
  guarantee a maximum loss or erase gap risk.
- For bullish pivot, requires target reward after costs/slippage of at least
  1.5 times effective sizing risk. This implies more than 5.25% price upside
  at the minimum 3.5% sizing distance, rather than the narrative's inconsistent
  3–4% target example.
- Preserves conservative stop-before-target intrabar priority, explicit
  rejection reasons, the daily equity curve and profile provenance in metrics.
- Rejects combination with paper admission policies or positional strategies.
  Explicit baseline calls and paper plans retain approved rules.

## Resolutions by strategy

1. **EMA20/50 bullish pivot:** keep production promotion paused pending causal
   validation. Compare the protected research profile against the baseline;
   report turnover, costs, gap losses and target rejections. The narrative's
   claim of more than 80% churn reduction requires a new run.
2. **VWMA9/26 swing:** compare resting structural protection and conservative
   sizing with its conditional VWMA exit. Separately test half at 1.5R followed
   by cost-adjusted breakeven protection. Do not combine changes initially.
3. **EMA20/50 swing:** use the same protection/sizing experiment. Separately
   investigate partial profits and the trailing exit using daily price paths.
4. **Medium EMA50/100 positional:** preserve yearly R1 partial profits and
   current 0.5% risk. Test two-close bearish-setup confirmation against the
   original exit; a losing exit alone does not prove premature liquidation.
5. **Long EMA100/200 positional:** preserve existing risk and partials; apply
   the same separate bearish-exit experiment. A 24-trade sample is insufficient
   justification for immediate 2–2.5% risk or profitability promotion.

Further experiments: completed prior-session NIFTY 50 close above EMA50 for new
swing entries, with missing index data explicitly blocking entries when the
filter is enabled. Requires point-in-time index bars, unavailable here.

Run baseline and each experiment over matching dates with identical capital,
all candidate signals and costs. Reconcile partial-fill quantities and fees,
report daily marked equity/drawdown and END_OF_TEST separately, and validate on
unseen data. No performance rerun or projected-return claim accompanies this
commit. No automatic paper/production promotion is included.
