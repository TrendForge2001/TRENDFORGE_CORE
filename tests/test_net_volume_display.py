"""Displayed volume must preserve the strategy's candle sign."""

import pytest

from indicators.net_volume import signed_net_volume
from webapp.stock_report_document import price_chart


@pytest.mark.parametrize(
    ("opening", "close", "volume", "expected"),
    [
        (10, 11, 250, 250),
        (11, 10, 250, -250),
        (10, 10, 250, 0),
        (10, 11, None, None),
        (10, 11, -1, None),
        (10, 11, float("nan"), None),
    ],
)
def test_signed_volume(opening, close, volume, expected):
    assert (
        signed_net_volume({"open": opening, "close": close, "volume": volume})
        == expected
    )


def test_export_has_signed_bars_and_zero_reference():
    chart = price_chart(
        {
            "price": {"source": "Test fixture"},
            "candles": [
                {"date": "2026-12-01", "open": 10, "close": 11, "volume": 250},
                {"date": "2026-12-02", "open": 11, "close": 10, "volume": 300},
            ],
        },
        view="Net Volume",
    )
    assert "Net Volume" in chart
    assert "#35d2a5" in chart and "#f37682" in chart
    assert "-300" in chart and "<rect" in chart and "<line" in chart
    assert "<polyline" not in chart
