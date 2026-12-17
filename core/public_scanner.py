"""Guest scanner with a fixed universe and independent public-data requests."""

from datetime import datetime
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse

from services.trading_calendar import latest_completed_session

SYMBOLS = ("RELIANCE", "TCS", "INFY")
IST = ZoneInfo("Asia/Kolkata")
CACHE_SECONDS = 300
_cache = {}
_lock = Lock()


def _load(symbol, completed_session):
    import yfinance as yf

    frame = yf.Ticker(f"{symbol}.NS").history(
        period="6mo", interval="1d", auto_adjust=False, timeout=8,
    )
    if frame.empty:
        return None
    frame = frame.sort_index()
    if frame.index.tz is not None:
        frame.index = frame.index.tz_convert(IST)
    close = frame.loc[frame.index.date <= completed_session, "Close"].dropna()
    if len(close) < 51:
        return None
    fast = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
    slow = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
    return close.index[-1].date(), float(close.iloc[-1]), fast, slow


def _scan(symbol, completed_session):
    with _lock:
        now = monotonic()
        cached = _cache.get(symbol)
        if cached and cached[0] == completed_session and now < cached[1]:
            return cached[2]
        try:
            result = _load(symbol, completed_session)
        except Exception:  # Third-party failures are displayed as unavailable.
            result = None
        _cache[symbol] = completed_session, monotonic() + CACHE_SECONDS, result
        return result


async def public_scanner(request):
    selected = request.query_params.get("symbol")
    if selected is not None and selected not in SYMBOLS:
        return HTMLResponse("Choose a listed NSE symbol.", status_code=400)
    options = "".join(
        f'<option{" selected" if symbol == selected else ""}>{symbol}</option>'
        for symbol in SYMBOLS
    )
    result_html = ""
    if selected:
        session = latest_completed_session(datetime.now(IST))
        result = await run_in_threadpool(_scan, selected, session)
        if result is None:
            result_html = '<p role="status">Public market data is unavailable. Try again in a few minutes.</p>'
        else:
            day, close, fast, slow = result
            verdict = (
                "Data delayed"
                if day != session
                else "Trend matched"
                if close > fast > slow
                else "Trend did not match"
            )
            result_html = f"""
                <section aria-label="Scan result">
                  <h2>{selected} · {verdict}</h2>
                  <p>Daily candle {day:%d %b %Y}</p>
                  <dl><dt>Close</dt><dd>₹{close:,.2f}</dd>
                      <dt>EMA20</dt><dd>₹{fast:,.2f}</dd>
                      <dt>EMA50</dt><dd>₹{slow:,.2f}</dd></dl>
                </section>
            """
    return HTMLResponse(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TrendForge Public Scanner</title>
<style>
  body {{ background:#101720;color:#eef3f8;font:1rem system-ui;margin:0 }}
  main {{ max-width:42rem;margin:3rem auto;padding:0 1.25rem }}
  p {{ color:#b8c7d8;line-height:1.55 }}
  section,form {{ border:1px solid #34465c;border-radius:.75rem;padding:1rem;margin:1rem 0 }}
  select,button {{ font:inherit;padding:.6rem;margin:.25rem;border-radius:.35rem }}
  button {{ background:#58dfbb;color:#10221b;border:0;cursor:pointer }}
  dl {{ display:grid;grid-template-columns:1fr 1fr;gap:.5rem }} dd {{ margin:0 }}
</style></head>
<body><main><h1>TrendForge Public Scanner</h1>
<p>Check whether the daily close is above EMA20 and EMA20 is above EMA50.
Daily candles are sourced from Yahoo Finance and may be delayed.</p>
<form action="/public/scanner" method="get">
<label for="symbol">NSE stock</label>
<select id="symbol" name="symbol">{options}</select>
<button type="submit">Run scan</button>
</form>{result_html}</main></body></html>""", headers={"Cache-Control": "no-store"})
