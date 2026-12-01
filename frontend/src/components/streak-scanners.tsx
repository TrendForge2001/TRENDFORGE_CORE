"use client";

import { useState } from "react";
import scanners from "@/lib/streak-scanners.json";
import { Facts } from "./ui/data-table";
import { useWorkspace } from "./workspace-state";

type ScanResult = {
  candle_at: string;
  metric_unit: string;
  rows: { symbol: string; status: "match" | "no_match" | "unavailable"; close?: number; metric?: number | null; reason?: string }[];
};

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
  const { read } = useWorkspace();
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<ScanResult | null>(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(scanners[0].id);
  const scanner = scanners.find((candidate) => candidate.id === selected) ?? scanners[0];
  const note = reviewNotes[scanner.number];

  async function run() {
    setRunning(true);
    setError("");
    setResult(null);
    try {
      setResult(await read<ScanResult>(`workbench/streak-scan/${scanner.id}`, {
        method: "POST",
        body: "{}",
      }));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to run scanner.");
    } finally {
      setRunning(false);
    }
  }
  const matches = result?.rows.filter(row => row.status === "match") ?? [];
  const unavailable = result?.rows.filter(row => row.status === "unavailable") ?? [];

  return (
    <>
      <header className="page-heading">
        <div>
          <h1>Streak Scanners</h1>
          <a href="/app/workbench/strategy-basket/">Open EMA and pivot strategy basket</a>
          <p>{scanners.length} Nifty 50 scanners using completed Kite candles.</p>
        </div>
      </header>
      <section className="panel streak-catalog">
        <label htmlFor="streak-scanner">Scanner</label>
        <select
          id="streak-scanner"
          value={selected}
          disabled={running}
          onChange={(event) => {
            setSelected(event.target.value);
            setResult(null);
            setError("");
          }}
        >
          {scanners.map(({ id, name, timeframe }) => (
            <option value={id} key={id}>{name} · {timeframe}</option>
          ))}
        </select>

        <div><button className="button primary" type="button" onClick={run} disabled={running}>
          {running ? "Scanning Nifty 50…" : "Run scanner"}
        </button></div>
        {running && <p role="status">Fetching completed candles from Kite…</p>}
        {error && <p role="alert" className="negative">{error}</p>}
        {result && (
          <section aria-label="Scan results" aria-live="polite">
            <h2>Scan results</h2>
            <Facts label="Scan totals" rows={[
              ["Matches", matches.length],
              ["No match", result.rows.length - matches.length - unavailable.length],
              ["Unavailable", unavailable.length],
              ["Completed candle", new Date(result.candle_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) + " IST"],
            ]} />
            {matches.length > 0 && (
              <div className="table-scroll"><table aria-label="Streak scanner matches">
                <thead><tr><th>Stock</th><th>Close</th><th>Metric</th></tr></thead>
                <tbody>{matches.map(row => <tr key={row.symbol}>
                  <th scope="row">{row.symbol}</th><td>₹{row.close?.toFixed(2)}</td>
                  <td>{row.metric != null ? row.metric.toFixed(2) + result.metric_unit : "—"}</td>
                </tr>)}</tbody>
              </table></div>
            )}
            {!!unavailable.length && (
              <details><summary>Unavailable stocks</summary>
                <table className="tf-facts"><tbody>{unavailable.map(row => <tr key={row.symbol}><th scope="row">{row.symbol}</th><td>{row.reason}</td></tr>)}</tbody></table>
              </details>
            )}
          </section>
        )}
        <article aria-labelledby="streak-scanner-name">
          <h2 id="streak-scanner-name">{scanner.name}</h2>
          <p className="muted">{scanner.category} · {scanner.bias} · {scanner.tier}</p>
          <table className="tf-facts" aria-label="Details"><tbody>
            <tr><th scope="row">Timeframe</th><td>{scanner.timeframe}</td></tr>
            <tr><th scope="row">Universe</th><td>{scanner.universe}</td></tr>
            <tr><th scope="row">Minimum candles</th><td>{[17, 32].includes(scanner.number) ? 254 : scanner.minBars}</td></tr>
            <tr><th scope="row">Workbook status</th><td>{scanner.status}</td></tr>
          </tbody></table>
          <h3>Indicators</h3>
          <p>{scanner.indicators}</p>
          <h3>Scanner conditions</h3>
          <table className="tf-facts"><tbody><tr><th scope="row">Condition</th><td className="tf-rule">{scanner.conditions}</td></tr></tbody></table>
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
