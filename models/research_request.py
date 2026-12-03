"""Validated research input, independent of HTTP routing."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from config.scanner_capacity import MAX_BACKTEST_SYMBOLS
from config.stock_lists import EQUITY_STOCK_LISTS


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbols: list[str] = Field(min_length=1, max_length=MAX_BACKTEST_SYMBOLS)
    strategy_id: str = Field(min_length=1, max_length=80)
    horizon: Literal[
        "intraday", "short_swing", "short_term", "medium_term", "long_term"
    ]
    stock_list: str = Field(max_length=80)
    short_borrow_available: StrictBool = False
    period: Literal["30d", "45d", "60d", "1y", "2y", "5y"] | None = None
    strategy_ids: list[str] | None = Field(default=None, min_length=1, max_length=19)
    cost_bps: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)
    slippage_bps: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)
    initial_capital: float | None = Field(
        default=None, ge=1000, le=1_000_000_000, allow_inf_nan=False
    )
    risk_fraction: float | None = Field(
        default=None, gt=0, le=0.02, allow_inf_nan=False
    )
    max_positions: int | None = Field(default=None, ge=1, le=3, strict=True)
    move_stop_after_partial: StrictBool | None = None

    @field_validator("stock_list")
    @classmethod
    def official_list(cls, value):
        if value not in EQUITY_STOCK_LISTS:
            raise ValueError("Choose a constituent stock list for research")
        return value
