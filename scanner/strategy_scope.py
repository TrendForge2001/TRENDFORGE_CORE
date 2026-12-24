"""Current scanner/entry scope; persisted positions keep their exit lineage."""

PAUSED_HORIZONS = frozenset({"intraday", "short_swing"})


def active_modes():
    from scanner.strategy_registry import list_strategies

    return tuple(
        mode
        for mode in ("intraday", "swing", "positional")
        if list_strategies(mode=mode)
    )


def effective_modes(values=None):
    available = active_modes()
    output = []
    for value in values or available:
        mode = str(value or "").strip().lower()
        if mode not in {"intraday", "swing", "positional"}:
            raise ValueError("modes must contain only intraday, swing or positional")
        if mode in available and mode not in output:
            output.append(mode)
    if not output:
        raise ValueError("At least one active scanner mode is required")
    return output


def require_entry_scope(strategy_id, *, mode, horizon=None, allow_research=False):
    from scanner import positional_paper
    from scanner.strategy_registry import get_strategy, list_strategies

    if positional_paper.enabled() and strategy_id in positional_paper.FROZEN:
        raise ValueError(
            "Frozen research strategy: new scans and backtests are disabled"
        )
    from scanner import positional_core

    if positional_core.weekly_yearly(strategy_id) and mode != "positional":
        raise ValueError(
            "Daily Net Volume entries are retired; "
            "select weekly positional yearly pivots"
        )
    if strategy_id not in {row["strategy_id"] for row in list_strategies()}:
        raise ValueError("This strategy is retired for new scans and entries")
    definition = get_strategy(strategy_id)
    if (
        (
            definition.get("implementation_status") == "gemini_research_only"
            or definition.get("family") == "scanner_expansion"
        )
        and not allow_research
        and not definition.get("paper_eligible")
    ):
        raise ValueError(
            "This strategy is quarantined to research; paper entries are disabled"
        )
    if definition.get("implementation_status") == "suspended_bearish":
        raise ValueError("Bearish strategies are paused for new scans and entries")
    if definition.get("implementation_status") == "suspended_horizon" or (
        definition.get("family") == "approved_horizon_rules"
        and (mode in PAUSED_HORIZONS or horizon in PAUSED_HORIZONS)
    ):
        raise ValueError("Intraday and short-swing scanners and new entries are paused")
