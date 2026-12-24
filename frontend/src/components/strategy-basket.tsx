"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { jobActive, type BasketJob } from "@/lib/trading-desk";
import TradePlan from "./trade-plan";
import { money } from "@/lib/model";
import { Facts } from "./ui/data-table";
import { useWorkspace } from "./workspace-state";

type Scope = { strategy_id?: string; basket_policy_version?: string; count: number; page_size: number; revision: string; candle_at: string; stale_membership: boolean };
type Candidate = { strategy_id?: string; strategy_evaluations?: { strategy_id: string; status: string; reason?: string }[]; pivot_extensions?: Record<string, number>;
  target_name?: string; second_target_name?: string; final_target_name?: string; stop_reference_name?: string;
  symbol: string; name?: string; status: string; entry?: number; exit?: number; stop_reference?: number;
  second_exit?: number; final_exit?: number; ltp?: number | null; ltp_at?: string | null;
  reason?: string; first_target_r?: number; pivot?: number; pivot_name?: string | null; signal_close?: number;
  ema20?: number; ema50?: number; ema100?: number; rsi?: number; volume?: number; volume_ma20?: number; volume_multiple?: number | null;
  rsi_passed?: boolean; volume_passed?: boolean;
};
type SavedRun = { id: string; scope: Scope; rows: Candidate[] };
const price = (value?: number | null) => value == null ? "—" : money(value);

export default function StrategyBasket() {
  const { read, notify, catalog } = useWorkspace();
  const priorJob = useRef<BasketJob | undefined>(undefined);
  const [strategyId, setStrategyId] = useState("tf_netvol_ema_rsi_pivot");
  const [job, setJob] = useState<BasketJob>();
  const [filter, setFilter] = useState("setups");
  const [plan, setPlan] = useState<Candidate>();
  const [runId, setRunId] = useState("");
  const [previous, setPrevious] = useState<SavedRun>();
  const [loadingSaved, setLoadingSaved] = useState(true);
  const [showPrevious, setShowPrevious] = useState(false);
  const [scope, setScope] = useState<Scope>();
  const [rows, setRows] = useState<Candidate[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController(); let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const [saved, currentJob] = await Promise.all([
          read<{ active?: SavedRun; completed?: SavedRun }>("workbench/ema-pivot-basket/saved", { signal: controller.signal }),
          read<BasketJob>("workbench/ema-pivot-basket/jobs", { signal: controller.signal }),
        ]);
        if (controller.signal.aborted) return;
        setJob(currentJob); setRunning(jobActive(currentJob));
        const matching = [saved.active, saved.completed].find(run => run?.id === currentJob.run_id);
        const run = currentJob.run_id ? matching : saved.active ?? saved.completed;
        if (!run && currentJob.run_id) { setRunId(currentJob.run_id); setScope(currentJob.scope); setRows([]); }
        if (priorJob.current?.run_id === currentJob.run_id && priorJob.current?.status !== currentJob.status && currentJob.status === "completed") notify("Basket scan completed. Review the saved setups.");
        priorJob.current = currentJob;
        if (run) { if (jobActive(currentJob)) setStrategyId(run.scope.strategy_id ?? "tf_netvol_ema_rsi_pivot"); setRunId(run.id); setScope(run.scope); setRows(run.rows); }
        if (saved.completed) setPrevious(saved.completed);
        setError(currentJob.error ?? "");
      } catch (failure) { if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Basket progress unavailable."); }
      finally {
        if (!controller.signal.aborted) { setLoadingSaved(false); timer = setTimeout(poll, 4000); }
      }
    }
    void poll(); return () => { controller.abort(); clearTimeout(timer); };
  }, [read, notify]);

  async function scan(resume = false, sendToPaper = false) {
    setError("");
    try {
      const result = await read<BasketJob>(resume ? "workbench/ema-pivot-basket/jobs/control" : "workbench/ema-pivot-basket/jobs", {
        method: "POST", body: JSON.stringify(resume ? { run_id: job?.run_id, action: "resume" } : { request_id: crypto.randomUUID(), send_to_paper: sendToPaper, strategy_id: strategyId }),
      });
      setJob(result); setRunning(jobActive(result)); setShowPrevious(false);
      if (!resume) { setRunId(result.run_id ?? ""); setRows([]); setScope(result.scope); }
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Unable to queue basket scan."); }
  }
  async function pause() {
    try {
      const result = await read<BasketJob>("workbench/ema-pivot-basket/jobs/control", { method: "POST", body: JSON.stringify({ run_id: job?.run_id, action: "pause" }) });
      setJob(result); setRunning(false);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Unable to pause scan."); }
  }
  const visible = showPrevious && previous ? previous.rows : rows;
  const selected = visible.filter(row => ["wait", "candidate"].includes(row.status));
  const displayed = visible.filter(row => filter === "all" || (filter === "setups" ? ["wait", "candidate"].includes(row.status) : filter === "filtered" ? ["ema_filtered", "momentum_filtered"].includes(row.status) : row.status === filter));
  const unavailable = visible.filter(row => row.status === "unavailable");
  const stages = {
    ema: visible.filter(row => row.status === "momentum_filtered" || row.rsi != null).length,
    rsi: visible.filter(row => row.rsi_passed === true || (row.rsi_passed == null && row.rsi != null && row.rsi > 50)).length,
    volume: visible.filter(row => row.rsi != null && row.status !== "momentum_filtered").length,
    pivot: selected.filter(row => row.status === "candidate").length,
  };
  const priorMomentumEvidenceMissing = visible.some(row => row.status === "momentum_filtered" && row.rsi_passed == null);
  const paperStrategies = catalog.strategies.filter(strategy => strategy.lifecycle === "PAPER");
  const executionProfile = catalog.strategies.find(strategy => strategy.strategy_id === strategyId)?.execution_profile;
  const extension = executionProfile?.interval === "1wk" ? 12 : 8;
  const isNetVolume = ["tf_netvol_ema_rsi_pivot", "tf_netvol_long_term"].includes(strategyId);
  return <>
    <label htmlFor="basket-strategy">Strategy</label><select id="basket-strategy" value={strategyId} disabled={running} onChange={event => setStrategyId(event.target.value)}>{paperStrategies.length > 2 && <option value="all">All strategies</option>}{paperStrategies.map(strategy => <option value={strategy.strategy_id} key={strategy.strategy_id}>{strategy.name}</option>)}</select>
    <header className="page-heading"><div><h1>Strategy Basket</h1><p>{executionProfile?.universe ?? "NIFTY 500"} · {executionProfile?.interval === "1wk" ? "Completed weekly signals" : "Enabled paper strategies"}</p></div></header>
    <section className="panel streak-catalog">
      {isNetVolume ? <><p>{strategyId === "tf_netvol_long_term" ? "EMA50 must be above EMA100, with close within 8% above EMA50." : `EMA20 must be above EMA50, with close within ${extension}% above EMA20.`} RSI-14 must be between 50 and 70 and rising or above its 5-bar average. Require bullish signed volume above 1.2× the prior 20-bar average and a positive 5-bar signed-volume sum.</p>
      <p>Enter on a bounce or breakout at {strategyId === "tf_netvol_long_term" || executionProfile?.pivot_period === "YEAR" ? "yearly" : "monthly"} S1, P or R1 with at least 1.5R to the first target. Use S2 below entry for the protective stop, falling back to S3 only when S2 is invalid. Recheck the same 1.5R minimum at the actual fill. Book half at the first target and the rest at the next, or exit the full position when only R3 remains. Heavy selling below the fast EMA also triggers an exit.</p>
      </> : <p>{strategyId === "all" ? "Evaluate the selected strategies with their own completed signal timeframe, universe, stops and targets. They share one paper account and its capital limits." : catalog.strategies.find(strategy => strategy.strategy_id === strategyId)?.description}</p>}
      <p className="muted">Scans run in the background. You can close this page and return later. Progress is saved after every batch and recovered after a service restart. Pause takes effect after the in-flight batch.</p>
      <p>Scan and send to paper queues qualifying setups from the completed scan. Native stop/target, fresh quote and shared account checks apply. NET VOLUME additionally requires price ≥ ₹100 and its index regime filter; its remaining stop moves to entry + 0.30% after booking half.</p>
      <div className="paper-tabs">
        <button className="button primary" disabled={running || loadingSaved} onClick={() => void scan(false, true)}>Scan and send to paper</button>
        <button className="button" disabled={running || loadingSaved} onClick={() => void scan()}>Scan only</button>
        {job && ["paused", "failed"].includes(job.status) && <button className="button" onClick={() => void scan(true)}>Resume background scan</button>}
        {running && <button className="button" onClick={() => void pause()}>Pause after this batch</button>}
      </div>
      {job?.run_id && <div className="basket-job-banner" role="status"><strong>{jobActive(job) ? "Scanning in the background" : `Background scan · ${job.status}`}</strong><span>{job.offset} / {job.scope?.count ?? "—"} stocks saved</span><progress value={job.offset} max={job.scope?.count ?? 1} aria-label="Background basket progress" /><small>You can leave this page. <Link href="/command-centre">Follow it in Command Centre →</Link></small></div>}
      {scope && <div role="status"><Facts label="Scan progress" rows={[
        ["Stocks evaluated", `${rows.length} / ${scope.count}`],
        ["Candidates", rows.filter(row => row.status === "candidate").length],
        ["Unavailable", rows.filter(row => row.status === "unavailable").length],
        ["Completed candle session", scope.candle_at],
        ["Constituents", scope.stale_membership ? "Cached membership" : "NSE membership"],
      ]} /></div>}
      {error && <p role="alert" className="negative">{error}</p>}
      {scope && <p className="muted">Results: {scope.strategy_id === "all" ? "All strategies" : catalog.strategies.find(strategy => strategy.strategy_id === scope.strategy_id)?.name ?? "Short Term NET VOLUME"}</p>}
      {scope && !["net-volume-basket-paper-v9-s2-s3-stops", "scanner-expansion-paper-v1-fixed-50000"].includes(scope.basket_policy_version ?? "") && <p className="warning">Saved results use an earlier policy. Start a fresh scan to apply the current strategy rules.</p>}
      {scope && !running && rows.length < scope.count && <p className="warning">Partial results. {scope.count - rows.length} stocks remain unevaluated.</p>}
      {previous && previous.id !== runId && <button className="button" onClick={() => setShowPrevious(!showPrevious)}>
        {showPrevious ? "Show current scan" : "Show last completed basket"}
      </button>}
      {showPrevious && previous && <p>Showing completed basket for {previous.scope.candle_at}.</p>}
      {!!visible.length && !isNetVolume && <section aria-label="Strategy results"><h3>Strategy results</h3><Facts label="Qualifying stocks per strategy" rows={paperStrategies.filter(strategy => strategyId === "all" || strategy.strategy_id === strategyId).map(strategy => [strategy.name, visible.filter(row => row.strategy_evaluations ? row.strategy_evaluations.some(item => item.strategy_id === strategy.strategy_id && item.status === "candidate") : row.strategy_id === strategy.strategy_id && row.status === "candidate").length])} /></section>}
      {!!visible.length && isNetVolume && <section aria-label="Scan stage results">
        <h2>Filter stages</h2>
        <table className="tf-facts" aria-label="Strategy basket filter stages">
          <thead><tr><th scope="col">Stage</th><th scope="col">Rule</th><th scope="col">Stocks passed</th></tr></thead>
          <tbody>
            <tr><th scope="row">EMA proximity</th><td>{scope?.strategy_id === "tf_netvol_long_term" ? "EMA50 above EMA100, close within 8% above EMA50" : `EMA20 above EMA50, close within ${extension}% above EMA20`}</td><td>{stages.ema}</td></tr>
            <tr><th scope="row">RSI</th><td>RSI-14 between 50 and 70 with momentum</td><td>{priorMomentumEvidenceMissing ? "Available on a fresh scan" : stages.rsi}</td></tr>
            <tr><th scope="row">Volume</th><td>Signed volume above 1.2× prior SMA20 and positive 5-bar sum</td><td>{stages.volume}</td></tr>
            <tr><th scope="row">Pivot plan</th><td>S1/P/R1 bounce or breakout with at least 1.5R to first target</td><td>{stages.pivot}</td></tr>
          </tbody>
        </table>
      </section>}
      {selected.some(row => row.reason === "Yearly R1–R3 or second support unavailable at this price") &&
        <p className="muted">Saved results use the earlier pivot summary. A fresh scan will show the available levels and specific blockers.</p>}
      <div className="basket-filter"><label>Show stocks <select value={filter} onChange={event => setFilter(event.target.value)}><option value="setups">Qualifying and waiting setups</option><option value="candidate">Candidates</option><option value="wait">Waiting for a trade plan</option><option value="filtered">Filtered by indicators</option><option value="unavailable">Unavailable data</option><option value="all">All evaluated stocks</option></select></label><span>{displayed.length} stocks shown</span></div>
      <div className="basket-stock-cards">{displayed.map(row => <article className="basket-stock-card" key={row.symbol}><div className="section-line"><div><strong>{row.symbol}</strong><small>{row.name}</small></div><span className={`small-tag ${row.status === "candidate" ? "positive" : "warning"}`}>{row.status === "candidate" ? "Qualified" : row.status === "wait" ? "Trade plan waiting" : row.status === "unavailable" ? "Data unavailable" : "Filtered"}</span></div><div className="basket-card-values"><div><small>Signal close</small><strong>{price(row.signal_close ?? row.entry)}</strong></div><div><small>RSI14 · 50–70 + momentum</small><strong>{row.rsi?.toFixed(2) ?? "—"}</strong></div><div><small>Net Volume · above 1.2×</small><strong>{row.volume_multiple?.toFixed(2) ?? "—"}×</strong></div></div><p>{row.status === "candidate" ? "Native strategy conditions and trade plan passed. Paper admission is checked separately." : row.reason ?? "Indicator conditions have not passed."}</p><details><summary>Why this decision?</summary><div className="basket-card-values"><div><small>{scope?.strategy_id === "tf_netvol_long_term" ? "EMA50" : "EMA20"}</small><strong>{price(scope?.strategy_id === "tf_netvol_long_term" ? row.ema50 : row.ema20)}</strong></div><div><small>{scope?.strategy_id === "tf_netvol_long_term" ? "EMA100" : "EMA50"}</small><strong>{price(scope?.strategy_id === "tf_netvol_long_term" ? row.ema100 : row.ema50)}</strong></div><div><small>Stop</small><strong>{price(row.stop_reference)}</strong></div><div><small>First target</small><strong>{price(row.exit)}</strong></div></div><p className="muted">{scope?.strategy_id === "tf_netvol_long_term" ? "EMA50 must exceed EMA100; close must be within 8% above EMA50." : `EMA20 must exceed EMA50; close must be within ${extension}% above EMA20.`} RSI14 must be 50–70 with momentum. Signed buying volume must exceed 1.2× prior SMA20 with a positive 5-bar sum.</p></details>{row.entry != null && <button className="button" onClick={() => setPlan(row)}>View chart & trade plan</button>}</article>)}</div>
      {!!selected.length && <details className="basket-full-table"><summary>Detailed level table</summary><div className="table-scroll paper-ledger-scroll" tabIndex={0} role="region" aria-label="Scrollable strategy basket results"><table className="paper-ledger">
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
      </table></div></details>}
      {!!unavailable.length && <details><summary>Unavailable stock data</summary>
        <table className="tf-facts"><tbody>{unavailable.map(row => <tr key={row.symbol}><th scope="row">{row.symbol}</th><td>{row.reason}</td></tr>)}</tbody></table>
      </details>}
    </section>
    {plan && <TradePlan row={plan} onClose={() => setPlan(undefined)} />}
  </>;
}
