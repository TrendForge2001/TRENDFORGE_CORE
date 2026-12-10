"""Owner-requested paper exits against a fresh quote and exact position identity."""


class PaperPositionChanged(ValueError):
    pass


def close_position(paper, quotes, *, symbol, trade_id, now):
    runtime = paper.runtime

    def current():
        if (
            runtime._trade_ids.get(symbol) != trade_id
            or symbol not in runtime.portfolio.positions
        ):
            raise PaperPositionChanged(
                "Position changed or already closed. Refresh the book."
            )

    with runtime._state_lock:
        current()
    quote = quotes.prices(["NSE:" + symbol], now=now)["NSE:" + symbol]
    # Do not hold the book lock across provider I/O. Recheck the exact identity
    # afterwards so a late click cannot close a different, newly opened trade.
    with paper._entry_lock, runtime._state_lock:
        current()
        return paper.close_strategy_exit(
            symbol,
            quote["last_price"],
            exit_signal="MANUAL_PAPER_EXIT",
            exit_signal_at=quote["timestamp"],
            now=now,
        )
