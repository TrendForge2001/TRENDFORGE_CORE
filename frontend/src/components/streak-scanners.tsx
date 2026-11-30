"use client";

import { useState } from "react";
import scanners from "@/lib/streak-scanners.json";

const reviewNotes: Partial<Record<number, string>> = {
  7: "The SMA 21/50 stack is the base rule. The workbook gives differing optional longer averages.",
  8: "The formula uses SMA 200. The source notes leave SMA 100 versus SMA 200 unresolved.",
  13: "The breakout comparison is ambiguous: previous high or previous close. The notes use the prior 20 completed volumes as the baseline.",
  15: "The workbook specifies an RSI cross above 30 and also records a variant using 50.",
  17: "Allow 254 daily bars for the two separate 252-bar comparisons shown in the rule.",
  32: "Allow 254 daily bars for the two separate 252-bar comparisons shown in the rule.",
  33: "The formula uses Supertrend (7, 3). Keep (10, 3) as a distinct variant.",
  34: "The formula uses Supertrend (7, 3). Keep (10, 3) as a distinct variant.",
  37: "This 15-minute scanner needs the previous completed daily session’s high, low and close.",
};

export default function StreakScanners() {
  const [selected, setSelected] = useState(scanners[0].id);
  const scanner = scanners.find((candidate) => candidate.id === selected) ?? scanners[0];
  const note = reviewNotes[scanner.number];

  return (
    <>
      <header className="page-heading">
        <div>
          <h1>Streak Scanners</h1>
          <p>{scanners.length} Nifty 50 definitions from the workbook. Scan execution is pending.</p>
        </div>
      </header>
      <section className="panel streak-catalog">
        <label htmlFor="streak-scanner">Scanner</label>
        <select
          id="streak-scanner"
          value={selected}
          onChange={(event) => setSelected(event.target.value)}
        >
          {scanners.map(({ id, name, timeframe }) => (
            <option value={id} key={id}>{name} · {timeframe}</option>
          ))}
        </select>

        <article aria-labelledby="streak-scanner-name">
          <h2 id="streak-scanner-name">{scanner.name}</h2>
          <p className="muted">{scanner.category} · {scanner.bias} · {scanner.tier}</p>
          <dl className="streak-facts">
            <div><dt>Timeframe</dt><dd>{scanner.timeframe}</dd></div>
            <div><dt>Universe</dt><dd>{scanner.universe}</dd></div>
            <div><dt>Workbook minimum bars</dt><dd>{scanner.minBars}</dd></div>
            <div><dt>Workbook status</dt><dd>{scanner.status}</dd></div>
          </dl>
          <h3>Indicators</h3>
          <p>{scanner.indicators}</p>
          <h3>Scanner conditions</h3>
          <pre>{scanner.conditions}</pre>
          <h3>Workbook notes</h3>
          <p>{scanner.notes}</p>
          {note && (
            <>
              <h3>TrendForge review</h3>
              <p className="warning">{note}</p>
            </>
          )}
        </article>
      </section>
    </>
  );
}
