"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { human, money } from "@/lib/model";
import { useSearchParams } from "next/navigation";
import { downloadCore, useWorkspace } from "./workspace-state";

type Trade = Record<string, string | number | null>;
type Snapshot = {
  portfolio: { positions: Trade[]; realized_pnl: number; unrealized_pnl: number };
  closed_trades: Trade[];
  summary: { realized_pnl: number; closed_fills: number };
};
type Automation = {
  enabled: boolean; worker_running: boolean; blockers: string[];
  phase: string; universe: string; admission_mode: "validated" | "research";
  assume_short_borrow: boolean;
  target_symbols: string[] | null; target_strategy_ids: string[] | null;
};
type Readiness = {
  kill_switch?: boolean;
  can_open_new_positions?: boolean;
  entry_storage_policy?: { entry_allowed: boolean; mode: string };
  automatic_monitor?: { enabled?: boolean; running?: boolean; last_error?: string };
};
const periods = { all: "All time", daily: "Today", weekly: "This week", monthly: "This month", yearly: "This year" };
const fields = [
  ["LTP", "ltp", "last_price"], ["Open price", "entry_price", "average_price"],
  ["Close price", "exit_price"], ["Target", "target", "target2"], ["Stoploss", "stoploss"],
  ["Exchange", "exchange"], ["Qty", "quantity"], ["Segment", "segment"],
  ["Realised P&L", "realized_pnl"], ["Unrealised P&L", "unrealized_pnl"],
  ["Buy value", "buy_value"], ["Sell value", "sell_value"],
];

function Trades({ rows, closed }: { rows: Trade[]; closed: boolean }) {
  if (!rows.length) return <p className="muted">{closed ? "No closed fills for this period." : "No open paper positions."}</p>;
  return (
    <div className="table-scroll">
      <table>
        <caption>{closed ? "Closed paper fills" : "Open paper positions"}</caption>
        <thead><tr><th scope="col">Stock</th>{fields.map(([label]) => <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{rows.map((row, index) => (
          <tr key={`${row.symbol}-${row.id ?? index}-${index}`}>
            <th scope="row">{row.symbol}{closed && <small>{row.closed_at ?? row.realized_at}</small>}</th>
            {fields.map(([label, ...keys]) => {
              const value = keys.map(key => row[key]).find(item => item != null);
              return <td key={label}>{typeof value === "number" && label !== "Qty" ? money(value) : value ?? "—"}</td>;
            })}
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

export default function PaperTools() {
  const { read } = useWorkspace();
  const query = useSearchParams();
  const [validation, setValidation] = useState<unknown>();
  const [notice, setNotice] = useState("");
  const [view, setView] = useState<"positions" | "reports" | "readiness">("positions");
  const [period, setPeriod] = useState("all");
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [automation, setAutomation] = useState<Automation>();
  const [readiness, setReadiness] = useState<Readiness>();
  const [errors, setErrors] = useState<string[]>([]);
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const reportPeriod = view === "reports" ? period : "daily";
  const refresh = useCallback(async (signal?: AbortSignal) => {
    const replies = await Promise.allSettled([
      read<Snapshot>(`paper/trade-reports?period=${reportPeriod}`, { signal }),
      read<Automation>("paper/automation", { signal }),
      read<Readiness>("paper/readiness", { signal }),
    ]);
    if (signal?.aborted) return;
    setSnapshot(replies[0].status === "fulfilled" ? replies[0].value : undefined);
    setAutomation(replies[1].status === "fulfilled" ? replies[1].value : undefined);
    setReadiness(replies[2].status === "fulfilled" ? replies[2].value : undefined);
    setErrors(replies.flatMap(reply => reply.status === "rejected" ? [String(reply.reason.message ?? reply.reason)] : []));
  }, [read, reportPeriod]);
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      await refresh(controller.signal);
      if (!controller.signal.aborted) timer = setTimeout(poll, 15_000);
    }
    if (!busy) void poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [refresh, busy]);

  async function control(enabled: boolean) {
    if (busy || (enabled && (!automation || !confirmed))) return;
    setBusy(true);
    setActionError("");
    try {
      await read("paper/automation", {
        method: "PUT",
        body: JSON.stringify(enabled && automation ? {
          enabled: true, confirm_render_executor: true,
          universe: automation.universe, admission_mode: automation.admission_mode,
          symbols: automation.target_symbols, strategy_ids: automation.target_strategy_ids,
          assume_short_borrow: automation.assume_short_borrow,
        } : { enabled: false }),
      });
      setConfirmed(false);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Paper automation request failed.");
    } finally {
      setBusy(false);
    }
  }
  async function safetyControl(path: string, payload = {}) {
    setBusy(true);
    setActionError("");
    try {
      await read(path, { method: "POST", body: JSON.stringify(payload) });
      setNotice("Paper control accepted.");
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Paper control request failed.");
    } finally {
      setBusy(false);
    }
  }
  function paperEntry(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void safetyControl("paper/open", {
      symbol: String(data.get("symbol")).trim().toUpperCase(), side: data.get("side"),
      quantity: Number(data.get("quantity")), price: Number(data.get("price")),
      stoploss: Number(data.get("stoploss")), target2: Number(data.get("target2")),
    });
  }
  async function inspect(action: () => Promise<void>) {
    setBusy(true); setActionError("");
    try { await action(); }
    catch (error) { setActionError(error instanceof Error ? error.message : "Paper request failed."); }
    finally { setBusy(false); }
  }
  const canOpen = readiness?.can_open_new_positions === true &&
    readiness.entry_storage_policy?.entry_allowed === true && readiness.entry_storage_policy.mode !== "blocked";
  const monitor = readiness?.automatic_monitor;
  const startAllowed = !!automation?.worker_running && !automation.enabled &&
    !automation.blockers.length && readiness?.kill_switch === false &&
    monitor?.running === true && !monitor.last_error && confirmed;
  return (
    <>
      <header className="page-heading"><div><h1>Paper Trading</h1><p>Positions, closed fills and strategy automation.</p></div></header>
      <nav className="paper-tabs" aria-label="Paper trading views">
        {([["positions", "Open positions"], ["reports", "Trade reports"], ["readiness", "Strategy readiness"]] as const).map(([key, label]) => (
          <button type="button" key={key} className="button" aria-pressed={view === key} onClick={() => setView(key)}>{label}</button>
        ))}
      </nav>
      {errors.map((error, index) => <p role="status" className="warning" key={index}>{error}</p>)}
      <section className="panel streak-catalog">
        {view === "positions" && snapshot && <>
          <p>{snapshot.portfolio.positions.length} open · Unrealised P&amp;L {money(snapshot.portfolio.unrealized_pnl)} · Lifetime realised P&amp;L {money(snapshot.portfolio.realized_pnl)}</p>
          <Trades rows={snapshot.portfolio.positions} closed={false} />
          <details open={query.has("review_symbol")}><summary>Supervised paper entry</summary>
            <form className="tf-native-form" onSubmit={paperEntry}>
              <label>NSE symbol <input name="symbol" defaultValue={query.get("review_symbol") ?? ""} required /></label>
              <label>Paper side <select name="side"><option>BUY</option><option>SHORT</option></select></label>
              <label>Quantity <input name="quantity" type="number" min={1} defaultValue={1} required /></label>
              <label>Simulated entry <input name="price" type="number" min=".01" step="any" required /></label>
              <label>Stoploss <input name="stoploss" type="number" min={0} step="any" defaultValue={0} /></label>
              <label>Target <input name="target2" type="number" min={0} step="any" defaultValue={0} /></label>
              <div><button className="button" disabled={busy || !canOpen}>Open paper position</button></div>
            </form>
          </details>
        </>}
        {view === "reports" && <>
          <label htmlFor="paper-report-period">Trade report period</label>
          <select id="paper-report-period" value={period} onChange={event => { setSnapshot(undefined); setPeriod(event.target.value); }}>
            {Object.entries(periods).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
          <div><button className="button" disabled={busy || !snapshot} onClick={() => void inspect(() => downloadCore(`paper/trade-reports.xlsx?period=${period}`, `trendforge-paper-trades-${period}.xlsx`))}>Download trade report (.xlsx)</button></div>
          {snapshot && <><p>{snapshot.summary.closed_fills} fills · Realised P&amp;L {money(snapshot.summary.realized_pnl)}</p><Trades rows={snapshot.closed_trades} closed /></>}
        </>}
        {view !== "readiness" && !snapshot && !errors.length && <p role="status">Loading paper ledger…</p>}
        {view === "readiness" && <>
          <p>Automation {automation ? (automation.enabled ? "on" : "off") : "unavailable"} · Worker {automation ? (automation.worker_running ? "running" : "stopped") : "unavailable"} · Exit monitor {monitor ? (monitor.running ? "running" : "stopped") : "unavailable"} · Kill switch {readiness?.kill_switch == null ? "unavailable" : readiness.kill_switch ? "on" : "off"}</p>
          {automation && <p>Saved universe {automation.universe} · {human(automation.admission_mode)} admission</p>}
          {!!automation?.blockers.length && <ul>{automation.blockers.map((item, index) => <li key={index}>{human(item)}</li>)}</ul>}
          {monitor?.last_error && <p role="status" className="warning">The exit monitor reported an error.</p>}
          {automation && !automation.enabled && <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> Confirm the PC executor is stopped and use the Render paper book</label>}
          <div className="paper-tabs">
            <button type="button" className="button primary" disabled={busy || !startAllowed} onClick={() => void control(true)}>Start paper automation</button>
            <button type="button" className="button" disabled={busy} onClick={() => void control(false)}>Stop paper automation</button>
            <button type="button" className="button" disabled={busy || readiness?.kill_switch === true} onClick={() => void safetyControl("paper/kill-switch", { enabled: true })}>Activate kill switch</button>
            <button type="button" className="button" disabled={busy} onClick={() => void safetyControl("paper/monitor/tick")}>Run quote monitor</button>
            <button type="button" className="button" disabled={busy} onClick={() => void safetyControl("paper/strategy-monitor/tick")}>Run strategy exit monitor</button>
          </div>
          <div className="paper-tabs">
            <button className="button" disabled={busy || automation?.enabled === true} onClick={() => void safetyControl("technical/multi-strategy/validation/run", { universes: ["NIFTY 500"], modes: ["swing"], source: "all", limit: null })}>Validate saved strategies</button>
            <button className="button" disabled={busy} onClick={() => void inspect(async () => setValidation(await read("technical/multi-strategy/validation/status")))}>Check validation progress</button>
            <button className="button" disabled={busy || readiness?.kill_switch !== true} onClick={() => void safetyControl("paper/kill-switch", { enabled: false })}>Release kill switch</button>
          </div>
          {validation != null && <pre>{JSON.stringify(validation, null, 2)}</pre>}
        </>}
        {busy && <p role="status">Updating paper tools…</p>}
        {notice && <p role="status">{notice}</p>}
        {actionError && <p role="alert" className="negative">{actionError}</p>}
      </section>
    </>
  );
}
