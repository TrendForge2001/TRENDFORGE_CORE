"""Execution placement is explicit and independent of broker credentials."""

import os


def host_role():
    """Legacy local use is combined; a configured paper host is isolated."""
    value = os.getenv("TRENDFORGE_ROLE", "").strip().lower()
    if not value:
        value = (
            "paper"
            if os.getenv("TRENDFORGE_CLOUD_PAPER_EXECUTION", "false").lower() == "true"
            else "combined"
        )
    if value not in {"paper", "orders", "research", "workspace", "combined"}:
        raise ValueError("Unknown TRENDFORGE_ROLE")
    return value


def research_allowed():
    return (
        host_role() in {"research", "combined"}
        and os.getenv("TRENDFORGE_RESEARCH_EXECUTION", "enabled").lower() == "enabled"
    )


def validate_host_role():
    role = host_role()
    if (
        role in {"research", "workspace", "orders"}
        and os.getenv("TRENDFORGE_CLOUD_PAPER_EXECUTION", "false").lower() == "true"
    ):
        raise ValueError("This host role cannot start cloud paper execution")
    if (
        role == "research"
        and os.getenv("TRENDFORGE_MANUAL_KITE_ORDERS", "false").lower() == "true"
    ):
        raise ValueError("Research hosts cannot enable manual live orders")
    return role


def cloud_read_only() -> bool:
    return os.getenv("TRENDFORGE_CLOUD_READ_ONLY", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def on_render() -> bool:
    """Cloud resource limits apply even when paper execution is enabled."""
    return cloud_read_only() or os.getenv("RENDER", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
