"""Frozen pre-Net-Volume choices for the historical research browser harness."""


def install():
    import scanner.multi_strategy_engine as engine
    import scanner.strategy_horizons as horizons
    import scanner.strategy_registry as registry

    definitions = tuple(
        row
        for row in registry._PRE_SCOPE_STRATEGIES
        if row.modes != ("intraday",) and row.direction != "SHORT"
    )
    registry.STRATEGIES = engine.STRATEGIES = definitions
    registry._BY_ID = {
        **registry._SUSPENDED_BY_ID,
        **{row.strategy_id: row for row in definitions},
    }
    choices = frozenset(row.strategy_id for row in definitions)
    registry.SCANNER_CHOICE_IDS = horizons.SCANNER_CHOICE_IDS = choices
