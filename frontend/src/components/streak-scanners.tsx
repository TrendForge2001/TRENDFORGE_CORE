"use client";

import { useRef, useState } from "react";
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

type Scanner = (typeof scanners)[number];
type ScannerRun = { result?: ScanResult; error?: string };

function ScanResults({ result, daily }: { result: ScanResult; daily: boolean }) {
  const matches = result.rows.filter(row => row.status === "match");
  const unavailable = result.rows.filter(row => row.status === "unavailable");
  const stamp = new Date(result.candle_at);
  const date = stamp.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" });
  const time = stamp.toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" });
  return (
    <section aria-label="Scan results" aria-live="polite">
      <h3>Scan results</h3>
      <Facts label="Scan totals" rows={[
        ["Matches", matches.length],
        ["No match", result.rows.length - matches.length - unavailable.length],
        ["Unavailable", unavailable.length],
        ["Completed candle", daily ? date : `${date} ${time} IST`],
      ]} />
      {matches.length > 0 && (
        <div className="table-scroll streak-match-scroll"><table className="streak-match-table" aria-label="Streak scanner matches">
          <thead><tr><th scope="col">Stock</th><th scope="col">Close</th><th scope="col">Metric</th></tr></thead>
          <tbody>{matches.map(row => <tr key={row.symbol}>
            <th scope="row">{row.symbol}</th><td>{row.close != null ? `₹${row.close.toFixed(2)}` : "—"}</td>
            <td>{row.metric != null ? row.metric.toFixed(2) + result.metric_unit : "—"}</td>
          </tr>)}</tbody>
        </table></div>
      )}
      {!matches.length && <p>{unavailable.length === result.rows.length ? "Candle data was unavailable for this scan." : "No stocks matched this pattern."}</p>}
      {!!unavailable.length && (
        <details><summary>Unavailable stocks</summary>
          <Facts label="Unavailable stocks" rows={unavailable.map(row => [row.symbol, row.reason])} />
        </details>
      )}
    </section>
  );
}

const reversalIds = new Set([
  "tf_scan_hammer_1d",
  "tf_scan_inverted_hammer_15m",
  "tf_scan_bullish_engulfing_1h",
  "tf_scan_bearish_engulfing_1h",
]);

export default function StreakScanners({ reversalOnly = false, volumeOnly = false }: { reversalOnly?: boolean; volumeOnly?: boolean }) {
  const available = scanners.filter(scanner => volumeOnly ? "volumeMultiple" in scanner : reversalOnly ? reversalIds.has(scanner.id) : !("volumeMultiple" in scanner));
  const { read, universe } = useWorkspace();
  const [volumeUniverse, setVolumeUniverse] = useState(
    universe === "NIFTY TOTAL MARKET" ? "NIFTY TOTAL MARKET" : "NIFTY 50",
  );
  const [progress, setProgress] = useState("");
  const active = useRef<string | null>(null);
  const [running, setRunning] = useState<string | null>(null);
  const [runs, setRuns] = useState<Record<string, ScannerRun>>({});

  async function run(scanner: Scanner) {
    if (active.current) return;
    active.current = scanner.id;
    setRunning(scanner.id);
    setRuns(previous => ({ ...previous, [scanner.id]: {} }));
    try {
      const path = `workbench/streak-scan/${scanner.id}` +
        (volumeOnly ? `?universe=${encodeURIComponent(volumeUniverse)}` : "");
      const request = { method: "POST", body: "{}" };
      let result: ScanResult;
      if ("volumeMultiple" in scanner) {
        type VolumeJob = { status: string; result?: ScanResult; detail?: string; evaluated?: number; total?: number };
        let job = await read<VolumeJob>(path, request);
        while (job.status === "running") {
          setProgress(job.total ? `${job.evaluated ?? 0} / ${job.total} stocks evaluated` : "Waiting for the Research worker…");
          await new Promise(resolve => setTimeout(resolve, 4000));
          job = await read<VolumeJob>(path);
        }
        if (job.status !== "completed" || !job.result) {
          throw new Error(job.detail ?? "The scan worker restarted. Run the scanner again.");
        }
        result = job.result;
      } else {
        result = await read<ScanResult>(path, request);
      }
      setRuns(previous => ({ ...previous, [scanner.id]: { result } }));
    } catch (failure) {
      const error = failure instanceof Error ? failure.message : "Unable to run scanner.";
      setRuns(previous => ({ ...previous, [scanner.id]: { error } }));
    } finally {
      active.current = null;
      setRunning(null);
      setProgress("");
    }
  }

  return (
    <>
      <header className="page-heading">
        <div>
          <h1>{volumeOnly ? "Net Volume Scanners" : reversalOnly ? "Candlestick Patterns" : "Streak Scanners"}</h1>
          <p>{volumeOnly ? "Scan completed candles for bullish four-hour volume breakouts." : reversalOnly ? "Scan Nifty 50 for reversal patterns on completed Kite candles." : `${available.length} Nifty 50 scanners using completed Kite candles.`}</p>
        </div>
        {!volumeOnly && <a className="button" href="/app/workbench/strategy-basket/">Open Net Volume Scanners</a>}
      </header>
      {volumeOnly && <label>Scan universe <select value={volumeUniverse} disabled={running !== null}
        onChange={event => { setVolumeUniverse(event.target.value); setRuns({}); }}>
        <option>NIFTY 50</option><option>NIFTY TOTAL MARKET</option>
      </select></label>}
      <div className="strategy-grid streak-grid">
        {available.map(scanner => {
          const runState = runs[scanner.id];
          const note = reviewNotes[scanner.number];
          const heading = `streak-${scanner.id}`;
          return (
            <article className="panel strategy-card streak-card" key={scanner.id} aria-labelledby={heading}>
              <div className="section-line"><span className="small-tag">{scanner.timeframe}</span><span className="small-tag">{scanner.bias}</span></div>
              <h2 id={heading}>{scanner.name}</h2>
              <p className="muted">{scanner.category}</p>
              <div><button className="button primary" type="button" aria-label={`Run ${scanner.name}`}
                onClick={() => void run(scanner)} disabled={running !== null}>
                {running === scanner.id ? "Scanning…" : "Run scanner"}
              </button></div>
              <details>
                <summary>Scanner rules</summary>
                <Facts label="Scanner rules" rows={[
                  ["Tier", scanner.tier],
                  ["Universe", volumeOnly ? volumeUniverse : scanner.universe],
                  ["Minimum candles", [17, 32].includes(scanner.number) ? 254 : scanner.minBars],
                  ["Workbook status", scanner.status],
                  ["Indicators", scanner.indicators],
                  ["Conditions", <span className="tf-rule">{scanner.conditions}</span>],
                  ["Workbook notes", scanner.notes],
                  ...(note ? [["TrendForge review", note] as [string, string]] : []),
                ]} />
              </details>
              {running === scanner.id && <p role="status">{progress || "Fetching completed candles from Kite…"}</p>}
              {runState?.error && <p role="alert" className="negative">{runState.error}</p>}
              {runState?.result && <ScanResults result={runState.result} daily={scanner.timeframe === "Day"} />}
            </article>
          );
        })}
      </div>
    </>
  );
}
