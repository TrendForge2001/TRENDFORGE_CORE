"use client";

import { useState, type FormEvent } from "react";
import { Facts } from "./ui/data-table";

export default function StrategyBuilder() {
  const [draft, setDraft] = useState<Record<string, string> | null>(null);

  function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setDraft({
      name: String(fields.get("name")).trim(),
      timeframe: String(fields.get("timeframe")),
      entry: `Enter on the next candle after a completed bullish pivot breakout or reversal with at least ${fields.get("volume")}× the average volume of the previous 20 comparable candles.`,
      confirmation: String(fields.get("pattern")),
      stop: "Place the stop one tick below the qualifying pivot.",
      target: "Use the first pivot 5%–10% above the fill. Skip when no pivot qualifies.",
      status: "Research draft",
    });
  }

  function download() {
    if (!draft) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(draft, null, 2)], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "trendforge-strategy.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <>
    <header className="page-heading"><div><h1>Strategy Builder</h1>
      <p>Generate a research draft using volume, pivots, and candlestick patterns.</p></div></header>
    <section className="panel">
      <form onSubmit={generate}>
        <label>Strategy name <input name="name" required maxLength={80} pattern=".*\S.*" /></label>
        <label>Candle timeframe <select name="timeframe" defaultValue="4 hours"><option>4 hours</option><option>Daily</option></select></label>
        <label>Volume threshold <select name="volume"><option value="2">2×</option><option value="2.5">2.5×</option><option value="3">3×</option></select></label>
        <label>Reversal confirmation <select name="pattern"><option>Hammer or bullish engulfing</option><option>Hammer</option><option>Bullish engulfing</option></select></label>
        <button className="button primary" type="submit">Generate draft</button>
      </form>
      {draft && <section aria-live="polite"><h2>{draft.name}</h2>
        <Facts label="Strategy draft" rows={[
          ["Status", draft.status], ["Timeframe", draft.timeframe], ["Entry", draft.entry],
          ["Reversal confirmation", draft.confirmation], ["Stop", draft.stop], ["Target", draft.target],
        ]} />
        <button className="button" type="button" onClick={download}>Download draft</button>
      </section>}
    </section>
  </>;
}
