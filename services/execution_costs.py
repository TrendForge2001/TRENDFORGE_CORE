"""Compatibility imports for the shared execution-domain cost model."""

from execution.costs import (
    MODES,
    VERSION,
    exit_economics,
    fee,
    fill,
    model,
    validate,
    viable_target,
)

__all__ = [
    "VERSION",
    "MODES",
    "model",
    "validate",
    "fill",
    "fee",
    "viable_target",
    "exit_economics",
]
