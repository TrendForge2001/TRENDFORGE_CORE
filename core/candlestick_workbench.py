"""Owner-only candlestick scanner using the existing Streak scan API."""

from html import escape

from starlette.responses import HTMLResponse

from scanner.streak_rules import catalog

PATTERNS = (
    "tf_scan_hammer_1d",
    "tf_scan_inverted_hammer_15m",
    "tf_scan_bullish_engulfing_1h",
    "tf_scan_bearish_engulfing_1h",
)


async def candlestick_page(_request):
    rules = catalog()
    options = "".join(
        f'<option value="{key}">{escape(rules[key]["name"])} · '
        f'{escape(rules[key]["timeframe"])}</option>'
        for key in PATTERNS
    )
    return HTMLResponse(
        """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TrendForge · Candlestick Patterns</title>
<style>
body{margin:0;background:#0e141d;color:#e8eff9;font:1rem system-ui}
main{max-width:64rem;margin:2rem auto;padding:0 1rem}
a{color:#67dfba}nav{display:flex;gap:1rem;flex-wrap:wrap}
section{border:1px solid #314052;background:#151e2b;border-radius:.75rem;padding:1rem}
select,button{font:inherit;padding:.5rem;margin:.3rem;border-radius:.35rem}
button{background:#65dfba;color:#14251f;border:0}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:.65rem;border-bottom:1px solid #314052}
[hidden]{display:none}p{line-height:1.5}
</style>
<main><nav aria-label="Scanner views">
<a href="/app/workbench/scanner/">Scanner Workbench</a>
<a href="/app/workbench/streak-scanners/">Streak Scanners</a>
<a href="/app/workbench/candlestick-patterns/" aria-current="page">Candlestick Patterns</a>
</nav><h1>Candlestick Patterns</h1>
<p>Scan NIFTY 50 for reversal patterns on completed Kite candles.</p>
<section><form id="scan">
<label for="pattern">Reversal pattern</label><select id="pattern">"""
        + options
        + """</select><button type="submit">Run scan</button></form>
<p id="status" role="status"></p>
<table id="matches" hidden><caption>Pattern matches</caption>
<thead><tr><th scope="col">Stock</th><th scope="col">Close</th></tr></thead>
<tbody></tbody></table>
<details id="unavailable" hidden><summary>Unavailable stocks</summary><ul></ul></details>
</section></main>
<script>
const form = document.querySelector("#scan");
const pattern = document.querySelector("#pattern");
const button = form.querySelector("button");
const status = document.querySelector("#status");
const table = document.querySelector("#matches");
const rows = table.querySelector("tbody");
const unavailable = document.querySelector("#unavailable");
const errors = unavailable.querySelector("ul");
form.addEventListener("submit", async (event) => {
    event.preventDefault();
    button.disabled = pattern.disabled = true;
    table.hidden = unavailable.hidden = true;
    rows.replaceChildren();
    errors.replaceChildren();
    status.textContent = "Scanning completed candles…";
    try {
        const response = await fetch("/app/workbench/api/core/workbench/streak-scan/" + pattern.value, {
            method: "POST",
            headers: {"Content-Type": "application/json", "X-TrendForge-Workbench": "1"},
            body: "{}",
        });
        if (response.redirected) throw new Error("Your owner session expired. Sign in again.");
        const result = await response.json();
        if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Scan unavailable.");
        let matched = 0;
        for (const item of result.rows) {
            if (item.status === "match") {
                const row = rows.insertRow();
                row.insertCell().textContent = item.symbol;
                row.insertCell().textContent = typeof item.close === "number" ? "₹" + item.close.toFixed(2) : "—";
                matched++;
            } else if (item.status === "unavailable") {
                const entry = document.createElement("li");
                entry.textContent = item.symbol + " · " + (item.reason || "Candle data unavailable");
                errors.append(entry);
            }
        }
        const missing = errors.childElementCount;
        table.hidden = matched === 0;
        unavailable.hidden = missing === 0;
        const stamp = new Intl.DateTimeFormat("en-IN", {
            timeZone: "Asia/Kolkata",
            dateStyle: "medium",
            ...(pattern.value.endsWith("_1d") ? {} : {timeStyle: "short"}),
        }).format(new Date(result.candle_at));
        status.textContent = matched + " matched · " + (result.rows.length - matched - missing)
            + " no match · " + missing + " unavailable · " + stamp + " IST";
    } catch (failure) {
        status.textContent = failure.message || "Scan unavailable.";
    } finally {
        button.disabled = pattern.disabled = false;
    }
});
</script></html>"""
    )
