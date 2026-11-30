"use client";

import { useEffect, useRef, useState } from "react";
import { money } from "@/lib/model";
import { useWorkspace } from "./workspace-state";

type Scope = { count: number; page_size: number; revision: string; candle_at: string; stale_membership: boolean };
type Candidate = {
  symbol: string; name?: string; status: string; entry?: number; exit?: number; stop_reference?: number;
  second_exit?: number; final_exit?: number; ltp?: number | null; ltp_at?: string | null;
  reason?: string; first_target_r?: number;
};
const price = (value?: number | null) => value == null ? "—" : money(value);

export default function StrategyBasket() {
  const { read } = useWorkspace();
  const current = useRef<AbortController | null>(null);
  const [scope, setScope] = useState<Scope>();
  const [rows, setRows] = useState<Candidate[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => () => current.current?.abort(), []);

  async function scan(resume = false) {
    if (current.current) return;
    const controller = new AbortController();
    current.current = controller;
    if (!resume) {
      setRows([]); setScope(undefined);
    }
    setRunning(true); setError("");
    try {
      const response = resume && scope ? scope : await read<Scope>("workbench/ema-pivot-basket", { signal: controller.signal });
      setScope(response);
      for (let offset = resume ? rows.length : 0; offset < response.count && !controller.signal.aborted; offset += response.page_size) {
        const params = new URLSearchParams({
          revision: response.revision, candle_at: response.candle_at, offset: String(offset),
        });
        const batch = await read<{rows: Candidate[]}>(`workbench/ema-pivot-basket?${params}`, {
          method: "POST", body: "{}", signal: controller.signal,
        });
        if (!controller.signal.aborted) setRows(previous => [...previous, ...batch.rows]);
      }
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Basket scan failed.");
    } finally {
      if (current.current === controller) {
        current.current = null;
        setRunning(false);
      }
    }
  }
  const selected = rows.filter(row => ["wait", "candidate"].includes(row.status));
  const unavailable = rows.filter(row => row.status === "unavailable");
  return <>
    <header className="page-heading"><div><h1>Strategy Basket</h1><p>Nifty Total Market · Daily EMA 20/50 and yearly Fibonacci pivots</p></div></header>
    <section className="panel streak-catalog">
      <p>Close must be within 1% above both EMAs. Wilder RSI-14 must exceed 50, and volume must exceed SMA-20.</p>
      <p>Entry requires a daily pivot reclaim and at least 2R to R1. Take 50% at yearly R1 and manage the balance toward R2–R3. The conditional exit uses RSI below 30 with a gap down, or above-average selling volume with a close below the second support.</p>
      <p className="muted">Kite requests start at least 3.25 seconds apart for this scan. Keep this page open while batches run. Basket prices are for review.</p>
      <div className="paper-tabs">
        <button className="button primary" disabled={running} onClick={() => void scan()}>Scan Nifty Total Market</button>
        {scope && !running && rows.length < scope.count && <button className="button" onClick={() => void scan(true)}>Resume scan</button>}
        {running && <button className="button" onClick={() => current.current?.abort()}>Stop scanning</button>}
      </div>
      {scope && <p role="status">{rows.length} / {scope.count} evaluated · {selected.filter(row => row.status === "candidate").length} candidates · {unavailable.length} unavailable · Session {scope.candle_at}{scope.stale_membership ? " · Cached membership" : ""}</p>}
      {error && <p role="alert" className="negative">{error}</p>}
      {scope && !running && rows.length < scope.count && <p className="warning">Partial results. {scope.count - rows.length} stocks remain unevaluated.</p>}
      {!!selected.length && <div className="table-scroll"><table>
        <thead><tr>{["Stock", "LTP", "Entry reference", "First exit", "R2 / R3", "Stop reference", "R to R1", "Status"].map(label => <th key={label}>{label}</th>)}</tr></thead>
        <tbody>{selected.map(row => <tr key={row.symbol}>
          <th scope="row">{row.symbol}{row.name && row.name !== row.symbol && <small>{row.name}</small>}</th><td title={row.ltp_at ?? undefined}>{price(row.ltp)}</td>
          <td>{price(row.entry)}</td><td>{price(row.exit)}</td><td>{price(row.second_exit)} / {price(row.final_exit)}</td>
          <td>{price(row.stop_reference)}</td><td>{row.first_target_r == null ? "—" : row.first_target_r.toFixed(2)}</td>
          <td>{row.status === "candidate" ? "Ready for review" : row.reason}</td>
        </tr>)}</tbody>
      </table></div>}
      {!!unavailable.length && <details><summary>Unavailable stock data</summary>
        <ul>{unavailable.map(row => <li key={row.symbol}>{row.symbol} · {row.reason}</li>)}</ul>
      </details>}
    </section>
  </>;
}
