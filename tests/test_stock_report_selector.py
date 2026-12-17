"""A saved short-term choice must not survive in the long-term report selector."""

from streamlit.testing.v1 import AppTest


def test_classic_report_resets_stale_strategy_and_tracks_both_horizons():
    app = AppTest.from_string(
        "from webapp.stock_report_workspace import render_stock_report_workspace\n"
        "render_stock_report_workspace(None)"
    )
    app.session_state["stock_report_horizon"] = "Long Term"
    app.session_state["stock_report_strategy_long_term"] = "Short Term NET VOLUME"
    app.run(timeout=20)
    assert not app.exception
    assert app.selectbox[0].options == ["Long Term NET VOLUME"]
    assert app.selectbox[0].value == "Long Term NET VOLUME"
    app.session_state["stock_report_horizon"] = "Short Term"
    app.run(timeout=20)
    assert not app.exception
    assert "Short Term NET VOLUME" in app.selectbox[0].options
    assert "ADX Trend Pullback" in app.selectbox[0].options
    assert app.selectbox[0].value == "Short Term NET VOLUME"
    app.session_state["stock_report_horizon"] = "Long Term"
    app.run(timeout=20)
    assert not app.exception
    assert app.selectbox[0].value == "Long Term NET VOLUME"
