"""Shared report visuals and standalone export. No external fonts or scripts."""

import html
import math
from datetime import datetime
from zoneinfo import ZoneInfo

from indicators.net_volume import signed_net_volume
from services.stock_report_service import finite, safe_url

PALETTE = ("#5741ff", "#ff9e20", "#ff516f", "#bc42d7", "#46caa7", "#79b3ff")
REPORT_CSS = """
.tf-stock-report{font-family:Inter,system-ui,sans-serif;

color:#f3f2f8;

background:#050506;


 line-height:1.65;

padding:24px;

border-radius:24px;

box-sizing:border-box;

}
.tf-stock-report *{box-sizing:border-box;

}
.tf-r-label{color:#aaa8b8;

font-size:12px;

letter-spacing:.07em;

text-transform:uppercase;

}
.tf-r-fragment{padding:0!important;
background:transparent;
border-radius:0;
}
.tf-r-heading{width:fit-content;
max-width:100%;
background:linear-gradient(100deg,#7732ff 0%,#ea008a 40%,#ff702c 75%,#efbd24);


 color:transparent;

background-clip:text;

font-size:34px;

font-weight:800;

line-height:1.2;


 margin:35px 0 22px;

letter-spacing:-.04em;

}
.tf-r-card{background:#101015;

border:1px solid #1d1d26;

border-radius:28px;

padding:26px;


 margin:18px 0;

break-inside:avoid;

}
.tf-r-hero{background:#20202d;

}
.tf-r-top{display:flex;

justify-content:space-between;

align-items:center;

gap:12px;

}
.tf-r-identity{display:flex;

gap:15px;

align-items:center;

}
.tf-r-icon{display:grid;

place-items:center;

background:#eeeefa;

color:#262332;


 width:58px;

height:58px;

border-radius:18px;

font-weight:800;

font-size:18px;

}
.tf-r-name{font-size:23px;

line-height:1.3;

font-weight:750;

}
.tf-r-company{font-size:14px;

color:#b6b4c1;

}
.tf-r-price{font-size:28px;

font-weight:750;

margin:12px 0;

}
.tf-r-pill{display:inline-block;

padding:5px 12px;

border-radius:30px;

background:#33323d;


 color:#d2d0de;

font-size:12px;

margin:6px 5px 0 0;

}
.tf-r-verdict{text-align:center;

min-width:130px;

background:#302b49;

border:1px solid #534775;


 padding:23px 18px;

border-radius:25px;

color:#e2dbff;

}
.tf-r-verdict strong{display:block;

font-size:25px;

line-height:1.3;

}
.tf-r-verdict.buy{background:linear-gradient(140deg,#bcffa8,#30d54e);

color:#17351e;

border:0;

}
.tf-r-verdict.exit{background:#ffcccf;

color:#75222c;

border:0;

}
.tf-r-verdict small{display:block;

margin-bottom:7px;

font-size:12px;

}
.tf-r-grid{display:grid;

grid-template-columns:repeat(2,minmax(0,1fr));

gap:12px;

}
.tf-r-metric{background:#303034;

padding:17px 18px;

border-radius:20px;

}
.tf-r-metric span{display:block;

color:#cbc9d2;

font-size:14px;

}
.tf-r-metric strong{font-size:21px;

line-height:1.4;

}
.tf-r-note{color:#a9a7b8;

font-size:12px;

margin-top:12px;

overflow-wrap:anywhere;

}
.tf-r-title{font-size:20px;

font-weight:650;

margin-bottom:18px;

}
.tf-r-levels{display:flex;

justify-content:space-between;

gap:16px;

flex-wrap:wrap;


 margin-bottom:15px;

font-size:13px;

}
.tf-r-levels strong{display:block;

font-size:18px;

}
.tf-r-list{padding-left:22px;

margin:15px 0;

}
.tf-r-list li{margin:0 0 17px;

padding-left:4px;

}
.tf-r-news a,.tf-r-note a{color:#c6b8ff;

text-decoration:none;

}
.tf-r-news{padding:15px 0;

border-bottom:1px solid #26232d;

}
.tf-r-svg{width:100%;

height:auto;

display:block;

overflow:visible;

}
.tf-r-legend{display:flex;

gap:16px;

flex-wrap:wrap;

font-size:13px;

}
.tf-r-dot{width:9px;

height:9px;

border-radius:50%;

display:inline-block;

margin-right:6px;

}
.tf-r-empty{color:#a9a7b8;

border:1px dashed #393441;

padding:24px;

border-radius:18px;

}
@media(max-width:600px){.tf-stock-report{padding:16px;

border-radius:18px;

}
 .tf-r-card{padding:20px 16px;

border-radius:24px;

}.tf-r-heading{font-size:28px;

}
 .tf-r-top{align-items:flex-start;

flex-wrap:wrap;

}.tf-r-name{font-size:20px;

}
 .tf-r-verdict{min-width:110px;

padding:17px 15px;

}.tf-r-verdict strong{font-size:20px;

}
 .tf-r-metric{padding:14px 12px;

border-radius:17px;

}.tf-r-metric strong{font-size:18px;

}}
@media print{body{background:#fff!important;

} .tf-stock-report{padding:0;

}
 .tf-r-card{break-inside:avoid;

}a{color:inherit!important;

}@page{margin:12mm;

}}
"""


def esc(value):
    return html.escape(str(value if value is not None else "Unavailable"))


def indian_number(value, decimals=2):
    value = finite(value)
    if value is None:
        return "Unavailable"
    integer, _, fraction = f"{abs(value):.{decimals}f}".partition(".")
    last = integer[-3:]
    prefix = integer[:-3]
    groups = []
    while prefix:
        groups.insert(0, prefix[-2:])
        prefix = prefix[:-2]
    text = ",".join([*groups, last])
    return ("-" if value < 0 else "") + text + ("." + fraction if decimals else "")


def money(value):
    return "₹" + indian_number(value) if finite(value) is not None else "Unavailable"


def stamp(value):
    try:
        return (
            datetime.fromisoformat(value)
            .astimezone(ZoneInfo("Asia/Kolkata"))
            .strftime("%d %b %Y · %H:%M IST")
        )
    except (AttributeError, TypeError, ValueError):
        return "Unknown"


def heading(text):
    return '<h2 class="tf-r-heading">' + esc(text) + "</h2>"


def card(title, content):
    return (
        '<section class="tf-r-card"><div class="tf-r-title">'
        + esc(title)
        + "</div>"
        + content
        + "</section>"
    )


def empty(text):
    return '<div class="tf-r-empty">' + esc(text) + "</div>"


def source(company):
    url = safe_url(company.get("source_url"))
    link = (
        '<a href="'
        + esc(url)
        + '" target="_blank" rel="noopener noreferrer">'
        + esc(company.get("source"))
        + "</a>"
        if url
        else esc(company.get("source") or "Unavailable")
    )
    return (
        '<div class="tf-r-note">Source: '
        + link
        + " · "
        + esc(company.get("reporting_basis") or "Basis unknown")
        + "<br>Fetched "
        + stamp(company.get("fetched_at"))
        + " · Ratio observation date: "
        + esc(company.get("facts_as_of") or "Not supplied by source")
        + "</div>"
    )


def hero(report):
    technical = report.get("technical") or {}
    price = report["price"]
    plan = report.get("trade_plan") or {}
    signal = technical.get("signal")
    verdict = {"BUY": "BUY", "SELL": "SELL", "EXIT": "EXIT"}.get(signal, "WAIT")
    horizon = {
        "short_term": "Swing · 1–3 months",
        "medium_term": "Medium term · 3–6 months",
        "long_term": "Positional · 6–12 months",
    }.get(report["horizon"], report["horizon"].replace("_", " ").title())
    failed = next(
        (row for row in plan.get("conditions", []) if not row["passed"]), None
    )
    reason = (
        (report.get("market_error") or {}).get("data_reason")
        or (
            gate_text(report, failed["condition"])
            if failed and verdict == "WAIT"
            else None
        )
        or {
            "BUY": "The strategy entry conditions passed.",
            "EXIT": "The strategy flagged an exit for an existing position.",
            "SELL": "The strategy flagged a sell signal.",
        }.get(verdict)
        or "Waiting for the strategy to confirm an entry."
    )
    levels = (
        ("Nearest support", plan.get("support")),
        ("Last completed close", price.get("value")),
        ("Nearest resistance", plan.get("resistance")),
    )
    metrics = "".join(
        f'<div class="tf-r-metric"><span>{label}</span>'
        f"<strong>{money(value)}</strong></div>"
        for label, value in levels
    )
    tone = {"BUY": "buy", "SELL": "exit", "EXIT": "exit"}.get(verdict, "")
    return (
        '<section class="tf-r-card tf-r-hero">'
        '<div class="tf-r-top"><div><div class="tf-r-name">'
        f"{esc(report['symbol'])}</div>"
        f'<div class="tf-r-company">{esc(report["company_name"])}</div></div>'
        f'<div class="tf-r-verdict {tone}"><strong>{verdict}</strong></div></div>'
        f'<span class="tf-r-pill">{esc(horizon)}</span><p>{esc(reason)}</p>'
        f'<div class="tf-r-grid">{metrics}</div>'
        f'<div class="tf-r-note">{esc(price.get("basis"))} · '
        f"{esc(price.get('bar_date'))}"
        f" · {esc(report['strategy']['name'])}</div></section>"
    )


def gate_text(report, key):
    technical = report.get("technical") or {}
    values = technical.get("indicators") or {}
    strategy_id = technical.get("strategy_id") or (
        report.get("strategy_provenance") or {}
    ).get("strategy_id")
    label = key.replace("_", " ").capitalize().replace("Rsi", "RSI")
    if strategy_id not in {"tf_netvol_ema_rsi_pivot", "tf_netvol_long_term"}:
        return label
    keys = {
        "rsi_momentum": (
            "RSI_WILDER_14",
            "requires RSI above 50 and below 70, rising or above its 5-bar average",
        ),
        "buying_volume": (
            "NET_VOLUME",
            "requires signed volume above 1.2× its prior 20-bar average "
            "and a positive 5-bar sum",
        ),
    }
    if key in keys:
        indicator, threshold = keys[key]
        return f"{label} ({indian_number(values.get(indicator))} · {threshold})"
    if key == "ema_trend_and_extension":
        fast, slow = (50, 100) if strategy_id == "tf_netvol_long_term" else (20, 50)
        limit = 12 if technical.get("interval") == "1wk" else 8
        return (
            f"EMA trend (EMA{fast} {money(values.get(f'EMA_{fast}'))}, "
            f"EMA{slow} {money(values.get(f'EMA_{slow}'))} · close above both in order "
            f"and within {limit}% of EMA{fast})"
        )
    if key == "headroom_to_first_target":
        return "Target room requires at least 1.5R to the first resistance target"
    if "pivot" in key and "reclaim" in key:
        return "Price must bounce off or reclaim S1, the central pivot, or R1"
    return label


def returns_table(report):
    candles = report.get("candles") or []
    if not candles or (latest := finite(candles[-1].get("close"))) is None:
        return empty("Completed daily closes are unavailable.")
    rows = []
    for label, sessions in (
        ("1 week", 5),
        ("1 month", 21),
        ("3 months", 63),
        ("6 months", 126),
        ("1 year", 252),
    ):
        prior = candles[-sessions - 1] if len(candles) > sessions else {}
        value = finite(prior.get("close"))
        change = f"{(latest / value - 1) * 100:+.2f}%" if value and value > 0 else "—"
        rows.append(
            f'<tr><th scope="row">{label}</th><td>{change}</td>'
            f"<td>{esc(prior.get('date') or '—')}</td></tr>"
        )
    return (
        "<table><thead><tr><th>Horizon</th><th>Price return</th>"
        "<th>From</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
        '<p class="tf-r-note">Close-to-close price changes over 5, 21, 63, 126 '
        "and 252 trading sessions.</p>"
    )


def rating_details(report):
    rating = report.get("rating") or {}
    component = report.get("technical_assessment") or {}
    score = finite(component.get("score"))
    technical = (
        f"{score:g}/60 · {component.get('state', 'UNAVAILABLE')}"
        if score is not None
        else component.get("reason") or "Technical component unavailable"
    )
    reason = (
        rating.get("reason")
        or "Matched actual institutional trade disclosures are required "
        "for a combined rating."
    )
    coverage = rating.get("data_coverage") or "NO_TRADE_DATA"
    rating_label = rating.get("rating") or "UNRATED"
    if rating_label in {"INSUFFICIENT_DATA", "NO_DATA"}:
        rating_label = "UNRATED"
    combined_score = finite(rating.get("score"))
    combined = (
        f"Combined score: {combined_score:g}/100. "
        if combined_score is not None
        else "Combined rating not available. "
    )
    return (
        '<div class="tf-r-note"><b>Technical component:</b> '
        + esc(technical)
        + "<br><b>Institutional coverage:</b> "
        + esc(coverage)
        + "<br>"
        + esc(rating_label.replace("_", " ") + " · " + combined + reason)
        + "</div>"
    )


def price_chart(report, count=126, *, view="Price"):
    rows = report.get("candles", [])[-count:]
    if len(rows) < 2:
        return empty("Completed candle history is unavailable.")
    net_view = view in {"Volume", "Net Volume"}
    if net_view:
        rows = [row for row in rows if signed_net_volume(row) is not None]
        if len(rows) < 2:
            return empty("Net Volume history is unavailable.")
    close = [row["close"] for row in rows]
    values = (
        [signed_net_volume(row) for row in rows]
        if net_view
        else [(v / close[0] - 1) * 100 for v in close]
        if view == "Returns"
        else close
    )
    from services.conditional_stock_plan import display_plan

    plan = display_plan(report)
    levels = (
        [
            ("Stoploss", plan.get("stop_reference"), "#ff526d"),
            (
                "Conditional entry" if plan.get("basis") else "Entry",
                plan.get("entry"),
                "#a48cff",
            ),
            ("Last close", close[-1], "#f8b53e"),
            (
                "2R target" if plan.get("basis") else "Target",
                next((v for v in plan.get("targets", []) if v is not None), None),
                "#2cce55",
            ),
        ]
        if view == "Price"
        else []
    )
    pivots = (report.get("trade_plan") or {}).get("pivot_levels") or {}
    bands = (
        [
            (key, v)
            for key in ("S1", "P", "R1")
            if (v := finite(pivots.get(key))) is not None
        ]
        if view == "Price"
        else []
    )
    available = [v for _, v, _ in levels if v is not None] + [v for _, v in bands]
    low = (
        min([0, *values]) if net_view or view == "Returns" else min(values + available)
    )
    high = max([0, *values]) if net_view else max(values + available)
    span = high - low or max(abs(high), 1) * 0.05
    low -= span * 0.08
    high += span * 0.14

    def y(value):
        return 255 - (value - low) / (high - low) * 225

    band_svg = "".join(
        f'<rect x="30" y="{y(value) - 4:.2f}" width="620" height="8" '
        f'fill="{color}" opacity=".22"><title>{label} · {money(value)}</title></rect>'
        f'<text x="655" y="{y(value) + 4:.2f}" fill="{color}" '
        f'font-size="10">{label}</text>'
        for (label, value) in bands
        for color in [{"S1": "#35d2a5", "P": "#d8ac52", "R1": "#f37682"}[label]]
    )
    points = " ".join(
        f"{30 + i * 620 / (len(values) - 1):.2f},{y(v):.2f}"
        for i, v in enumerate(values)
    )
    color = (
        "#a48cff" if net_view else "#3dd773" if values[-1] >= values[0] else "#ff657a"
    )
    lines = "".join(
        (
            f'<line x1="30" x2="650" y1="{y(v):.2f}" '
            f'y2="{y(v):.2f}" stroke="{color}" '
            f'stroke-dasharray="5 4"/><text x="30" '
            f'y="{y(v) - 8:.2f}" fill="{color}" '
            f'font-size="11">{esc(label)} · '
            f"{esc(money(v))}</text>"
        )
        for label, v, color in levels
        if v is not None
    )
    units = (
        "Net Volume (shares): +up candles, −down candles, 0 dojis"
        if net_view
        else "Return (%) from first displayed close"
        if view == "Returns"
        else "Daily close (₹)"
    )
    plot = (
        '<polyline points="'
        + points
        + '" fill="none" stroke="'
        + color
        + '" stroke-width="2.8"/>'
    )
    if net_view:
        zero_y = f"{y(0):.2f}"
        plot = f'<line x1="30" x2="650" y1="{zero_y}" y2="{zero_y}" stroke="#9996a9"/>'
        plot += "".join(
            f'<rect x="{30 + i * 620 / (len(values) - 1) - 2:.2f}" '
            f'y="{min(y(v), y(0)):.2f}" width="4" '
            f'height="{max(abs(y(v) - y(0)), 0.5):.2f}" '
            f'fill="{"#35d2a5" if v > 0 else "#f37682" if v < 0 else "#9996a9"}">'
            f"<title>{esc(rows[i]['date'])}: {v:,.0f}</title></rect>"
            for i, v in enumerate(values)
        )
    return (
        '<svg class="tf-r-svg" viewBox="0 0 680 300" role="img" aria-label="'
        + esc(units)
        + '"><title>'
        + esc(units)
        + "</title>"
        + band_svg
        + plot
        + lines
        + '<text x="30" y="286" fill="#9996a9" font-size="11">'
        + esc(rows[0]["date"])
        + (
            '</text><text x="650" y="286" text-anchor="en'
            'd" fill="#9996a9" font-size="11">'
        )
        + esc(rows[-1]["date"])
        + '</text></svg><div class="tf-r-note">'
        + esc(units)
        + " · "
        + esc(report["price"]["source"])
        + ". Shaded strips mark the selected strategy’s pivot references.</div>"
    )


def fundamentals(company):
    values = company.get("metrics") or {}
    items = [
        ("P/E ratio", values.get("pe"), ""),
        ("Sector P/E", values.get("sector_pe"), ""),
        ("Dividend yield", values.get("dividend_yield_pct"), "%"),
        ("Source market cap", values.get("market_cap_cr"), " Cr"),
        ("Source quote (₹)", values.get("source_price_inr"), ""),
    ]
    cells = []
    for label, value, suffix in items:
        text = (
            "Unavailable"
            if value is None
            else ("₹" if suffix == " Cr" else "")
            + indian_number(
                value, 0 if suffix == " Cr" and float(value).is_integer() else 2
            )
            + suffix
        )
        cells.append(
            '<div class="tf-r-metric"><span>'
            + esc(label)
            + "</span><strong>"
            + esc(text)
            + "</strong></div>"
        )
    note = ""
    if values.get("market_cap_cr") is not None:
        note = (
            '<p class="tf-r-note">Market cap and the source quote are company-source '
            "snapshot figures. The report header uses the completed exchange candle. "
            "A matched valuation date and share count are required "
            "to reconcile them.</p>"
        )
    return (
        '<div class="tf-r-grid">' + "".join(cells) + "</div>" + note + source(company)
    )


def ownership_chart(period):
    if not period or not period.get("complete"):
        return empty(
            "A complete dated ownership breakdown is unav"
            "ailable. Missing categories are not estimate"
            "d."
        )
    circumference = 2 * math.pi * 85
    offset = 0
    slices = []
    legends = []
    for i, row in enumerate(period["categories"]):
        length = row["percent"] / 100 * circumference
        color = PALETTE[i % len(PALETTE)]
        slices.append(
            f'<circle cx="130" cy="130" r="85" fill="none" '
            f'stroke="{color}" stroke-width="42" '
            f'stroke-dasharray="{length:.3f} '
            f'{circumference - length:.3f}" '
            f'stroke-dashoffset="{-offset:.3f}" '
            f'transform="rotate(-90 130 130)"/>'
        )
        legends.append(
            '<span><i class="tf-r-dot" style="background:'
            + color
            + '"></i>'
            + esc(row["category"])
            + f" · {row['percent']:.2f}%</span>"
        )
        offset += length
    return (
        (
            '<svg class="tf-r-svg" style="max-width:310px'
            ';margin:auto" viewBox="0 0 260 260" role="im'
            'g" aria-label="Reported shareholding percent'
            'ages">'
        )
        + "".join(slices)
        + (
            '<text x="130" y="128" fill="#f2eff8" text-an'
            'chor="middle" font-size="17" font-weight="70'
            '0">'
        )
        + esc(period["period"])
        + (
            '</text><text x="130" y="150" fill="#aaa6b9" '
            'text-anchor="middle" font-size="11">Reported'
            ' ownership</text></svg><div class="tf-r-lege'
            'nd">'
        )
        + "".join(legends)
        + '</div><div class="tf-r-note">Period end: '
        + esc(period["period_end"])
        + " · Ownership changes are not actual trade quantities.</div>"
    )


def financial_chart(company, *, metric="revenue_cr", frequency="annual"):
    rows = [
        row for row in company.get(frequency, []) if finite(row.get(metric)) is not None
    ][-5:]
    if not rows:
        return empty(
            "No sourced statement series with verified ₹ crore units is available."
        )
    values = [row[metric] for row in rows]
    low, high = min(0, min(values)), max(0, max(values))
    span = high - low or 1

    def y(value):
        return 235 - (value - low) / span * 175

    base = y(0)
    bars = []
    for i, row in enumerate(rows):
        x = 40 + i * 610 / len(rows)
        v = row[metric]
        top = min(base, y(v))
        height = max(abs(y(v) - base), 0.5)
        width = min(60, 430 / len(rows))
        color = "#2bc63f" if v >= 0 else "#ff526d"
        bars.append(
            f'<rect x="{x:.2f}" y="{top:.2f}" '
            f'width="{width:.2f}" height="{height:.2f}" '
            f'rx="6" fill="{color}"/><text '
            f'x="{x + width / 2:.2f}" y="{top - 12:.2f}" '
            f'text-anchor="middle" fill="#eeeaf5" '
            f'font-size="12">{v:,.2f}</text><text '
            f'x="{x + width / 2:.2f}" y="270" '
            f'text-anchor="middle" fill="#aaa6b9" '
            f'font-size="12">{esc(row["period"])}</text>'
        )
    return (
        '<div class="tf-r-note" style="text-align:right">All values in ₹ Cr · '
        + esc(company.get("reporting_basis") or "Basis unknown")
        + (
            '</div><svg class="tf-r-svg" viewBox="0 0 680'
            ' 290" role="img" aria-label="Reported financ'
            'ial statement chart"><line x1="25" x2="650" '
            'y1="'
        )
        + f"{base:.2f}"
        + '" y2="'
        + f"{base:.2f}"
        + '" stroke="#95929f"/>'
        + "".join(bars)
        + "</svg>"
    )


def bullets(items):
    return (
        '<ul class="tf-r-list">'
        + "".join("<li>" + esc(item) + "</li>" for item in items)
        + "</ul>"
    )


def trade_plan(report):
    from services.conditional_stock_plan import display_plan

    plan = display_plan(report)
    fields = [
        (
            "Conditional entry"
            if plan.get("status") == "CONDITIONAL_REFERENCE"
            else "Entry reference",
            plan.get("entry"),
        ),
        ("Stoploss reference", plan.get("stop_reference")),
        (
            "Target / profit exit",
            next((v for v in plan.get("targets", []) if v is not None), None),
        ),
    ]
    grid = (
        '<div class="tf-r-grid">'
        + "".join(
            '<div class="tf-r-metric"><span>'
            + esc(label)
            + "</span><strong>"
            + (
                money(value)
                if value is not None
                else "Awaiting valid setup"
                if label == "Entry reference"
                else "See exit rules below"
            )
            + "</strong></div>"
            for label, value in fields
        )
        + "</div>"
    )
    statuses = {
        "STALE_REFERENCE": (
            "Historical conditional references; refresh "
            "completed candles before considering entry."
        ),
        "CONDITIONAL_REFERENCE": (
            "Conditional research plan: a future 20-session breakout, support "
            "reference and projected 2R target. A scanner match is not required "
            "to view these levels; this is not a current BUY signal."
        ),
        "DATA_UNAVAILABLE": (
            "Strategy inputs are unavailable or incomplete; "
            "entry confirmation is blocked."
        ),
        "EXIT_SIGNAL": (
            "Exit signal for existing long positions. "
            "This does not open a short position."
        ),
        "ARMED": (
            "Strategy entry conditions passed. Paper risk checks are still required."
        ),
        "WAITING_CONFIRMATION": (
            "Reference levels are available; entry confirmation is pending."
        ),
        "NO_VALID_ENTRY_PLAN": (
            "No valid entry plan at the latest completed close. Targets or "
            "protective references do not satisfy the approved setup at this price."
        ),
    }
    message = statuses.get(
        plan.get("status"), "Strategy references require entry confirmation."
    )
    original = report.get("trade_plan") or {}
    if plan is not original and original.get("status") in statuses:
        message += " Selected approved strategy: " + statuses[original["status"]]
    conditions = (report.get("trade_plan") or {}).get("conditions") or []
    checks = bullets(
        [
            ("PASS · " if row["passed"] else "WAIT · ")
            + gate_text(report, row["condition"])
            for row in conditions
        ]
    )
    refs = (report.get("trade_plan") or {}).get("indicator_references") or {}
    refs_html = (
        (
            "<details><summary>Indicator and Fibonacci pivot references</summary>"
            + bullets(
                [
                    key.replace("_", " ") + ": " + money(value)
                    for key, value in refs.items()
                ]
            )
            + "</details>"
        )
        if refs
        else ""
    )
    return (
        '<p class="tf-r-note">'
        + esc(message)
        + "</p>"
        + grid
        + '<div class="tf-r-note">'
        + esc(plan.get("entry_order_type") or "No complete entry plan")
        + " · Proposed strategy references, not executed fills.</div>"
        + (
            "<details><summary>Entry conditions · "
            + str(sum(row["passed"] for row in conditions))
            + "/"
            + str(len(conditions))
            + " passed</summary>"
            + checks
            + "</details>"
            if conditions
            else ""
        )
        + (
            bullets(
                plan.get("conditions_text", [])
                + [
                    plan.get("reason", ""),
                    plan.get("exit_condition", ""),
                    plan.get("data_note", ""),
                ]
            )
            if plan.get("basis")
            else ""
        )
        + refs_html
        + bullets(
            list(report["strategy"]["stoploss_rules"])
            + list(report["strategy"]["target_rules"])
            + report["risk_notes"]
        )
    )


def news(report):
    if not report.get("news"):
        return empty(
            "No recent, dated source articles are availab"
            "le. No news driver is inferred."
        )
    return "".join(
        '<div class="tf-r-news"><a target="_blank" rel="noopener noreferrer" href="'
        + esc(item["url"])
        + '">'
        + esc(item["title"])
        + '</a><div class="tf-r-note">'
        + esc(item["source"])
        + " · "
        + (
            stamp(item["published_at"])
            if item.get("published_at")
            else esc(item.get("publication_date")) + " · time unknown"
        )
        + "</div></div>"
        for item in report["news"]
    )


def document(report):
    company = report["company"]
    ownership = company.get("shareholding") or []
    content = (
        hero(report)
        + card("Price & pivot references", price_chart(report))
        + heading("Overview")
        + bullets(report["overview"])
        + heading("Risks & Trade Plan")
        + trade_plan(report)
        + (card("Recent News Drivers", news(report)) if report.get("news") else "")
        + card("Price returns", returns_table(report))
        + heading("Fundamental insights")
        + card("⚡ Fundamentals", fundamentals(company))
        + card(
            "Shareholding",
            ownership_chart(ownership[-1] if ownership else None) + source(company),
        )
        + card(
            "Financials · Annual revenue and net profit",
            "<h4>Revenue</h4>"
            + financial_chart(company)
            + "<h4>Net profit</h4>"
            + financial_chart(company, metric="net_profit_cr")
            + source(company),
        )
        + card(
            "Net Volume · Candle-signed shares", price_chart(report, view="Net Volume")
        )
        + card(
            "Evaluation health & reasons",
            rating_details(report)
            + bullets(
                [
                    str(row.get("component"))
                    + " · "
                    + str(row.get("status"))
                    + ": "
                    + str(row.get("reason"))
                    for row in report.get("evaluation_diagnostics", [])
                ]
                or [
                    (
                        "This saved report has no recorded diagnostic panel; generate"
                        " a new report."
                    )
                ]
            )
            + bullets(
                [
                    str(key).replace("_", " ") + ": " + str(value)
                    for key, value in (report.get("strategy_provenance") or {}).items()
                ]
            ),
        )
    )
    return (
        (
            '<!doctype html><html lang="en"><meta charset'
            '="utf-8"><meta name="viewport" content="widt'
            'h=device-width,initial-scale=1"><title>'
        )
        + esc(report["symbol"])
        + (
            " · TrendForge stock report</title><style>bod"
            "y{margin:0;background:#050506;max-width:1000"
            "px;margin:auto}"
        )
        + REPORT_CSS
        + '</style><article class="tf-stock-report">'
        + content
        + '<p class="tf-r-note">Prepared for personal research and paper trading. '
        + "Market and company figures may be delayed. "
        "Verify source data before making investment decisions.</p>"
        + "</article></html>"
    )
