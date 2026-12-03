"""Provider-neutral fundamental types."""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(slots=True)
class FundamentalData:
    symbol: str
    company_name: str = ""
    sector: str = ""
    industry: str = ""
    market_cap: float = 0.0
    pe: float = 0.0
    pb: float = 0.0
    peg: float = 0.0
    eps: float = 0.0
    roe: float = 0.0
    roce: float = 0.0
    debt_to_equity: float = 0.0
    current_ratio: float = 0.0
    sales_growth: float = 0.0
    profit_growth: float = 0.0
    opm: float = 0.0
    npm: float = 0.0
    dividend_yield: float = 0.0
    promoter_holding: float = 0.0
    fii_holding: float = 0.0
    dii_holding: float = 0.0
    pledged: float = 0.0
    eps_growth: float = 0.0
    earnings_today: bool = False
    dividend_today: bool = False
    bonus_issue: bool = False
    stock_split: bool = False
    last_updated: str = ""


class FundamentalProvider(ABC):
    @abstractmethod
    def get_fundamentals(self, symbol: str) -> FundamentalData:
        raise NotImplementedError
