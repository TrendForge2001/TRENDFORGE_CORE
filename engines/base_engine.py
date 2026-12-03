"""Common engine contract used throughout TrendForge."""

from __future__ import annotations

from models.engine_contract import EngineResult

from abc import ABC, abstractmethod
from typing import Any


class BaseEngine(ABC):
    """Abstract contract for all TrendForge analysis engines."""

    @abstractmethod
    def evaluate(self, stock: dict[str, Any]) -> EngineResult:
        raise NotImplementedError


__all__ = ["BaseEngine", "EngineResult"]
