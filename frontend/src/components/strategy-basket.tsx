"use client";

import { useEffect, useRef, useState } from "react";
import { money } from "@/lib/model";
import { Facts } from "./ui/data-table";
import { useWorkspace } from "./workspace-state";

type Scope = { basket_policy_version?: string; count: number; page_size: number; revision: string; candle_at: string; stale_membership: boolean };
type Candidate = {
  target_name?: string; second_target_name?: string; final_target_name?: string; stop_reference_name?: string;
  symbol: string; name?: string; status: string; entry?: number; exit?: number; stop_reference?: number;
  second_exit?: number; final_exit?: number; ltp?: number | null; ltp_at?: string | null;
  reason?: string; first_target_r?: number; pivot?: number; pivot_name?: string | null; signal_close?: number;
  rsi?: number; volume?: number; volume_ma20?: number; volume_multiple?: number | null;
  rsi_passed?: boolean; volume_passed?: boolean;
};
type SavedRun = { id: string; scope: Scope; rows: Candidate[] };
const price = (value?: number | null) => value == null ? "—" : money(value);

export default function StrategyBasket() {
  const { read } = useWorkspace();
  const current = useRef<AbortController | null>(null);
  const [runId, setRunId] = useState("");
  const [previous, setPrevious] = useState<SavedRun>();
  const [loadingSaved, setLoadingSaved] = useState(true);
  const [showPrevious, setShowPrevious] = useState(false);
  const [scope, setScope] = useState<Scope>();
  const [rows, setRows] = useState<Candidate[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void read<{ active?: SavedRun; completed?: SavedRun }>("workbench/ema-pivot-basket/saved", { signal: controller.signal })
      .then(saved => {
        if (controller.signal.aborted) return;
        const run = saved.active ?? saved.completed;
        if (run) { setRunId(run.id); setScope(run.scope); setRows(run.rows); }
        if (saved.completed) setPrevious(saved.completed);
      })
      .catch(failure => { if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Saved basket unavailable."); })
      .finally(() => { if (!controller.signal.aborted) setLoadingSaved(false); });
    return () => { controller.abort(); current.current?.abort(); };
  }, [read]);

  async function scan(resume = false, sendToPaper = false) {
    if (current.current) return;
    const controller = new AbortController();
    current.current = controller;
    const id = resume ? runId : crypto.randomUUID();
    setRunId(id); setShowPrevious(false);
    if (!resume) {
      setRows([]); setScope(undefined);
    }
    setRunning(true); setError("");
    try {
      const response = resume && scope ? scope : await read<Scope>("workbench/ema-pivot-basket", { signal: controller.signal });
      setScope(response);
      const updated = resume ? [...rows] : [];
      for (let offset = updated.length; offset < response.count && !controller.signal.aborted; offset += response.page_size) {
        const params = new URLSearchParams({
          revision: response.revision, candle_at: response.candle_at, offset: String(offset), run_id: id,
        });
        if (offset === 0 && sendToPaper) params.set("send_to_paper", "true");
        const batch = await read<{rows: Candidate[]}>(`workbench/ema-pivot-basket?${params}`, {
          method: "POST", body: "{}", signal: controller.signal,
        });
        updated.push(...batch.rows);
        if (!controller.signal.aborted) setRows([...updated]);
      }
      if (updated.length === response.count && updated.some(row => row.status !== "unavailable") && !controller.signal.aborted) {
        setPrevious({ id, scope: response, rows: updated });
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
  const visible = showPrevious && previous ? previous.rows : rows;
  const selected = visible.filter(row => ["wait", "candidate"].includes(row.status));
  const unavailable = visible.filter(row => row.status === "unavailable");
  const stages = {
    ema: visible.filter(row => row.status === "momentum_filtered" || row.rsi != null).length,
    rsi: visible.filter(row => row.rsi_passed === true || (row.rsi_passed == null && row.rsi != null && row.rsi > 50)).length,
    volume: visible.filter(row => row.rsi != null && row.status !== "momentum_filtered").length,
    pivot: selected.filter(row => row.status === "candidate").length,
  };
  const priorMomentumEvidenceMissing = visible.some(row => row.status === "momentum_filtered" && row.rsi_passed == null);
  return <>
    <header className="page-heading"><div><h1>Strategy Basket</h1><p>Nifty Total Market · Daily EMA 20/50, Net Volume and yearly Fibonacci pivots</p></div></header>
    <section className="panel streak-catalog">
      <p>EMA20 must be above EMA50, with the daily close within 8% above EMA20. RSI-14 must be between 50 and 70 and rising or above its 5-bar average. Require bullish signed volume above 1.2× the prior 20-day average and a positive 5-day signed-volume sum.</p>
      <p>Enter on a bounce or breakout at yearly S1, P or R1 with at least 1.5R to the first target. Use the tighter valid EMA50 or pivot support for the protective stop and a 3.5% risk-sizing floor. Book half at the first target and the rest at the next, or exit the full position when only R3 remains. Heavy selling below EMA20 also triggers an exit.</p>
      <p className="muted">Kite requests start at least 3.25 seconds apart for this scan. Batches are saved on the server. Keep this page open to continue scanning and resume from the last saved batch after reopening.</p>
      <p>Scan and send to paper queues qualifying setups from the completed scan. Paper entries require at least ₹100, NIFTY 50 above its daily EMA50, and index RSI-14 above 48. After booking half, the remaining paper stop moves to entry + 0.30%.</p>
      <div className="paper-tabs">
        <button className="button primary" disabled={running || loadingSaved} onClick={() => void scan(false, true)}>Scan and send to paper</button>
        <button className="button" disabled={running || loadingSaved} onClick={() => void scan()}>Scan only</button>
        {scope && !running && rows.length < scope.count && <button className="button" onClick={() => void scan(true)}>Resume scan</button>}
        {running && <button className="button" onClick={() => current.current?.abort()}>Stop scanning</button>}
      </div>
      {scope && <div role="status"><Facts label="Scan progress" rows={[
        ["Stocks evaluated", `${rows.length} / ${scope.count}`],
        ["Candidates", rows.filter(row => row.status === "candidate").length],
        ["Unavailable", rows.filter(row => row.status === "unavailable").length],
        ["Completed candle session", scope.candle_at],
        ["Constituents", scope.stale_membership ? "Cached membership" : "NSE membership"],
      ]} /></div>}
      {error && <p role="alert" className="negative">{error}</p>}
      {scope && scope.basket_policy_version !== "ema-net-volume-pivot-basket-paper-v5" && <p className="warning">Saved results use earlier pivot rules. Start a fresh scan to apply the Net Volume strategy.</p>}
      {scope && !running && rows.length < scope.count && <p className="warning">Partial results. {scope.count - rows.length} stocks remain unevaluated.</p>}
      {previous && previous.id !== runId && <button className="button" onClick={() => setShowPrevious(!showPrevious)}>
        {showPrevious ? "Show current scan" : "Show last completed basket"}
      </button>}
      {showPrevious && previous && <p>Showing completed basket for {previous.scope.candle_at}.</p>}
      {!!visible.length && <section aria-label="Scan stage results">
        <h2>Filter stages</h2>
        <table className="tf-facts" aria-label="Strategy basket filter stages">
          <thead><tr><th scope="col">Stage</th><th scope="col">Rule</th><th scope="col">Stocks passed</th></tr></thead>
          <tbody>
            <tr><th scope="row">EMA proximity</th><td>EMA20 above EMA50 and close within 8% above EMA20</td><td>{stages.ema}</td></tr>
            <tr><th scope="row">RSI</th><td>RSI-14 between 50 and 70 with momentum</td><td>{priorMomentumEvidenceMissing ? "Available on a fresh scan" : stages.rsi}</td></tr>
            <tr><th scope="row">Volume</th><td>Signed volume above 1.2× prior SMA20 and positive 5-day sum</td><td>{stages.volume}</td></tr>
            <tr><th scope="row">Pivot plan</th><td>S1/P/R1 bounce or breakout with at least 1.5R to first target</td><td>{stages.pivot}</td></tr>
          </tbody>
        </table>
      </section>}
      {selected.some(row => row.reason === "Yearly R1–R3 or second support unavailable at this price") &&
        <p className="muted">Saved results use the earlier pivot summary. A fresh scan will show the available levels and specific blockers.</p>}
      {!!selected.length && <div className="table-scroll paper-ledger-scroll" tabIndex={0} role="region" aria-label="Scrollable strategy basket results"><table className="paper-ledger">
        <thead><tr>{["Stock", "LTP", "RSI-14", "Volume / MA-20", "Entry pivot", "Signal close", "First target", "Next / Final target", "Stoploss", "R to first target", "Status"].map(label => <th key={label}>{label}</th>)}</tr></thead>
        <tbody>{selected.map(row => <tr key={row.symbol}>
          <th scope="row">{row.symbol}{row.name && row.name !== row.symbol && <small>{row.name}</small>}</th><td title={row.ltp_at ?? undefined}>{price(row.ltp)}</td>
          <td>{row.rsi?.toFixed(2) ?? "—"}</td>
          <td>{row.volume_multiple == null ? "—" : `${row.volume_multiple.toFixed(2)}×`}
            {row.volume != null && row.volume_ma20 != null && <small>{Math.round(row.volume).toLocaleString("en-IN")} / {Math.round(row.volume_ma20).toLocaleString("en-IN")}</small>}
          </td>
          <td>{row.pivot_name ? `${row.pivot_name} · ${price(row.pivot)}` : price(row.pivot)}</td>
          <td>{price(row.signal_close ?? row.entry)}</td><td>{row.target_name && `${row.target_name} · `}{price(row.exit)}</td><td>{row.second_target_name && `${row.second_target_name} · `}{price(row.second_exit)} / {row.final_target_name && `${row.final_target_name} · `}{price(row.final_exit)}</td>
          <td>{row.stop_reference_name && `${row.stop_reference_name} · `}{price(row.stop_reference)}</td>
          <td>{row.first_target_r == null ? "—" : row.first_target_r.toFixed(2)}</td>
          <td className="basket-status">{row.status === "candidate" ? "Ready for review" : `Wait · ${row.reason ?? "Pivot setup incomplete"}`}</td>
        </tr>)}</tbody>
      </table></div>}
      {!!unavailable.length && <details><summary>Unavailable stock data</summary>
        <table className="tf-facts"><tbody>{unavailable.map(row => <tr key={row.symbol}><th scope="row">{row.symbol}</th><td>{row.reason}</td></tr>)}</tbody></table>
      </details>}
    </section>
  </>;
}
