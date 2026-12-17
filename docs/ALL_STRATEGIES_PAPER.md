# Owner-enabled all-strategy paper execution

The owner explicitly requested paper trading for all six current strategies.
TRENDFORGE_PAPER_ALL_STRATEGIES=true promotes the four expansion strategies to
paper eligibility alongside both Net Volume variants. Retired strategies, short
selling and live broker orders remain excluded.

One durable NIFTY 500 scan downloads each stock once and evaluates all six native
rules on the completed daily candles. Qualifying strategy/symbol candidates are
ranked together by first-target reward/risk, then symbol, and fresh quotes are
checked at admission. One symbol can have only one open position.

The existing ₹100,000 account, two concurrent positions and ₹50,000 trade budget
including entry fees apply globally. The daily count cap remains unlimited.
Quote freshness, coverage, market session, loss and kill-switch checks remain.
NET VOLUME retains its price/index filters; these are not copied onto unrelated
strategies. Each new expansion position freezes its signal evidence, native stop
and full target, and restores these exits even if entries are later disabled.
Existing Net Volume and older positions retain their recorded exit versions.

A fresh consumed-once start_all_strategies_paper operator command activates all
six explicitly. The Paper Trading page supports All strategies or one enabled
strategy and displays each strategy's open positions and manual close controls.
