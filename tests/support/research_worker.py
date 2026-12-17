"""Runs the production isolated worker with synthetic historical data only."""

from services.research_worker import main
from tests.support.legacy_research_catalog import install
from tests.support.weekly_browser_market import technical_service

if __name__ == "__main__":
    install()
    raise SystemExit(main(technical_service))
