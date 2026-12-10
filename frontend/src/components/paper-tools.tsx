"use client";

import { DataTable, Facts } from "./ui/data-table";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { human, money } from "@/lib/model";
import { explain } from "@/lib/trading-desk";
import { useSearchParams } from "next/navigation";
import { downloadCore, useWorkspace } from "./workspace-state";

type Trade = Record<string, string | number | null>;
type Snapshot = {
  portfolio: { positions: Trade[]; realized_pnl: number; unrealized_pnl: number };
  closed_trades: Trade[];
  summary: { realized_pnl: number; closed_fills: number };
};
type Automation = {
  enabled: boolean; worker_running: boolean; blockers: string[]; resume_required?: boolean;
  phase: string; universe: string; admission_mode: "validated" | "research";
  assume_short_borrow: boolean;
  target_symbols: string[] | null; target_strategy_ids: string[] | null;
  research_start?: { status: string; processed: number | null; total: number | null; blocker: string | null } | null;
  basket_handoff?: { status: string; run_id?: string; candidate_count?: number; opened_count?: number; rejections?: { symbol: string; reasons: string[] }[] } | null;
  strategies?: { strategy_id: string; name: string; modes: string[]; paper_eligible: boolean; entry_policy: string }[];
};
type Readiness = {
  kill_switch?: boolean;
  can_open_new_positions?: boolean;
  entry_storage_policy?: { entry_allowed: boolean; mode: string };
  automatic_monitor?: { enabled?: boolean; running?: boolean; last_error?: string; last_cycle_status?: string; last_success_at?: string; quote_issues?: Record<string, string>; last_strategy_monitor_error?: string };
};
const periods = { all: "All time", daily: "Today", weekly: "This week", monthly: "This month", yearly: "This year" };
const fields = [
  ["Strategy", "strategy_name"],
  ["LTP", "ltp", "last_price"], ["Open price", "entry_price", "average_price"],
  ["Close price", "exit_price"], ["Target", "target_price", "target", "target2"], ["Stoploss", "stoploss"],
  ["Exchange", "exchange"], ["Qty", "quantity"], ["Segment", "segment"],
  ["Realised P&L", "realized_pnl"], ["Unrealised P&L", "unrealized_pnl"],
  ["Buy value", "buy_value"], ["Sell value", "sell_value"],
];

function Trades({ rows, closed }: { rows: Trade[]; closed: boolean }) {
  if (!rows.length) return <p className="muted">{closed ? "No closed fills for this period." : "No open paper positions."}</p>;
  return (
    <><div className="paper-position-cards">{rows.map((row, index) => <article className="paper-position-card" key={`${row.symbol}-${index}`}><div><strong>{row.symbol}</strong><strong>{money(Number(closed ? row.realized_pnl ?? 0 : row.unrealized_pnl ?? row.pnl ?? 0))}</strong></div><small>{row.strategy_name ?? "Paper position"}</small><div className="basket-card-values">{[["Quantity", row.quantity], ["Entry", row.entry_price ?? row.average_price], ["LTP", row.ltp ?? row.last_price], ["Stop", row.stoploss], ["Target", row.target_price ?? row.target2]].map(([label, value]) => <div key={String(label)}><small>{label}</small><strong>{typeof value === "number" ? label === "Quantity" ? value : money(value) : "—"}</strong></div>)}</div></article>)}</div>
    <div className="table-scroll paper-ledger-scroll" role="region" tabIndex={0}
      aria-label={closed ? "Scrollable closed paper fills" : "Scrollable open paper positions"}>
      <table className="paper-ledger">
        <caption>{closed ? "Closed paper fills" : "Open paper positions"}</caption>
        <thead><tr><th scope="col">Stock</th>{fields.map(([label]) => <th scope="col" key={label} data-numeric={!["Exchange", "Segment", "Strategy"].includes(label)}>{label}</th>)}</tr></thead>
        <tbody>{rows.map((row, index) => (
          <tr key={`${row.symbol}-${row.id ?? index}-${index}`}>
            <th scope="row">{row.symbol}{closed && <small>{row.closed_at ?? row.realized_at}</small>}</th>
            {fields.map(([label, ...keys]) => {
              if (label === "Target") {
                const target = keys.map(key => row[key]).find(
                  (item): item is number => typeof item === "number" && Number.isFinite(item) && item > 0,
                );
                const trail = row.target_trail_price;
                return <td key={label} data-numeric={target != null} className="paper-target">
                  {target != null ? money(target) : row.target_condition ? <>
                    {typeof trail === "number" && <strong>{money(trail)} trail</strong>}
                    <span>{row.target_condition}</span>
                  </> : "—"}
                </td>;
              }
              const reported = keys.map(key => row[key]).find(item => item != null);
              const exchange = row.exchange || String(row.symbol ?? "").split(":").slice(0, -1)[0] || "NSE";
              const value = label === "Exchange" ? exchange
                : label === "Segment" ? (reported || (["NSE", "BSE"].includes(String(exchange)) ? "EQ" : undefined))
                : (["LTP", "Open price", "Close price", "Stoploss"].includes(label) && reported === 0)
                  ? undefined : reported;
              const numeric = !["Exchange", "Segment", "Strategy"].includes(label);
              return <td key={label} data-numeric={numeric}>
                {typeof value === "number" && label !== "Qty" ? money(value) : value ?? "—"}
              </td>;
            })}
          </tr>
        ))}</tbody>
      </table>
    </div></>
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

  const eligible = (automation?.strategies ?? []).filter(strategy =>
    strategy.paper_eligible && !["review_required", "confirmation_only"].includes(strategy.entry_policy),
  );

  async function control(enabled: boolean, allEligible = false) {
    if (busy || (enabled && (!automation || !confirmed))) return;
    setBusy(true);
    setActionError("");
    try {
      await read("paper/automation", {
        method: "PUT",
        body: JSON.stringify(enabled && automation ? {
          enabled: true, confirm_render_executor: true,
          universe: automation.universe, admission_mode: automation.admission_mode,
          symbols: automation.target_symbols,
          strategy_ids: allEligible ? eligible.map(strategy => strategy.strategy_id) : automation.target_strategy_ids,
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
  const researchStart = automation?.research_start;
  const validating = researchStart?.status === "running" || researchStart?.status === "starting";
  const startAllowed = !!automation?.worker_running && !automation.enabled &&
    !automation.blockers.length && !researchStart?.blocker && readiness?.kill_switch === false &&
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
      <section className="execution-banner" aria-label="Paper execution state"><h2>{automation == null ? "Execution status unavailable" : !automation.enabled ? "Paper automation is off" : automation.blockers.length ? "Automation on · new entries are waiting" : "Automation on · monitoring qualifying entries"}</h2><p>Signals, queued candidates and filled positions are separate stages. No new entry is guaranteed until quote, market-hour and account checks pass.</p>{!!automation?.blockers.length && <ul>{automation.blockers.map(reason => <li key={reason}>{explain(reason)}</li>)}</ul>}{automation?.basket_handoff && <p>Basket: {human(automation.basket_handoff.status)} · {automation.basket_handoff.candidate_count ?? 0} candidates · {automation.basket_handoff.opened_count ?? 0} positions opened.</p>}{automation?.basket_handoff?.rejections?.map(row => <p key={row.symbol}><strong>{row.symbol}</strong> · {row.reasons.map(explain).join(" ")}</p>)}</section>
      <section className="panel streak-catalog">
        {view === "positions" && snapshot && <>
          <Facts label="Paper position totals" rows={[["Open positions", snapshot.portfolio.positions.length], ["Unrealised P&L", money(snapshot.portfolio.unrealized_pnl)], ["Lifetime realised P&L", money(snapshot.portfolio.realized_pnl)]]} />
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
          {snapshot && <><Facts label="Paper trade totals" rows={[["Closed fills", snapshot.summary.closed_fills], ["Realised P&L", money(snapshot.summary.realized_pnl)]]} /><Trades rows={snapshot.closed_trades} closed /></>}
        </>}
        {view !== "readiness" && !snapshot && !errors.length && <p role="status">Loading paper ledger…</p>}
        {view === "readiness" && <>
          <Facts label="Paper trading readiness" rows={[
            ["Automation", automation ? (automation.enabled ? "On" : automation.resume_required ? "Resume required after restart" : "Off") : "Unavailable"],
            ["Worker", automation ? (automation.worker_running ? "Running" : "Stopped") : "Unavailable"],
            ["Exit monitor", monitor ? (monitor.running ? "Running" : "Stopped") : "Unavailable"],
            ["Latest monitor cycle", human(monitor?.last_cycle_status ?? "unavailable")],
            ["Last fresh quotes", monitor?.last_success_at],
            ["Kill switch", readiness?.kill_switch == null ? "Unavailable" : readiness.kill_switch ? "On" : "Off"],
            ["Saved universe", automation?.universe],
            ["Admission", automation && human(automation.admission_mode)],
            ["Research validation", researchStart && (validating && researchStart.total
              ? `${researchStart.processed ?? 0} of ${researchStart.total} stock-and-horizon checks`
              : human(researchStart.status))],
            ["Paper start blocker", researchStart?.blocker],
            ["Eligible strategies", automation?.strategies ? eligible.length : undefined],
            ["Enabled strategy scope", automation?.enabled
              ? (automation.target_strategy_ids?.length ?? eligible.length)
              : automation ? 0 : undefined],
            ["Entry blockers", automation?.blockers.map(human).join(", ") || (automation ? "None" : "Unavailable")],
            ["Quote error", monitor?.last_error],
            ["Strategy exit monitor error", monitor?.last_strategy_monitor_error],
          ]} />
          {automation?.basket_handoff && <Facts label="Strategy Basket paper handoff" rows={[
            ["Strategy Basket", human(automation.basket_handoff.status)],
            ["Basket candidates", automation.basket_handoff.candidate_count],
            ["Basket paper positions opened", automation.basket_handoff.opened_count],
          ]} />}
          {!!automation?.basket_handoff?.rejections?.length && <details>
            <summary>Basket entry rejections</summary>
            <Facts label="Basket entry rejections" rows={automation.basket_handoff.rejections.map(row => [
              row.symbol, row.reasons.map(human).join(", "),
            ])} />
          </details>}
          {Object.keys(monitor?.quote_issues ?? {}).length > 0 && <DataTable label="Quote issues by symbol" value={monitor?.quote_issues} />}
          {automation && !automation.enabled && <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> Confirm the PC executor is stopped and use the Render paper book</label>}
          {!!eligible.length && <details><summary>Eligible paper strategies ({eligible.length})</summary>
            <Facts label="Eligible paper strategies" rows={eligible.map(strategy => [
              strategy.name, automation?.enabled && (automation.target_strategy_ids == null ||
                automation.target_strategy_ids.includes(strategy.strategy_id)) ? "In enabled scope" : "Eligible",
            ])} />
          </details>}
          <div className="paper-tabs">
            <button type="button" className="button primary" disabled={busy || !startAllowed || !eligible.length}
              onClick={() => void control(true, true)}>{eligible.length ? `Start all ${eligible.length} eligible strategies` : "Start all eligible strategies"}</button>
            <button type="button" className="button" disabled={busy || !startAllowed} onClick={() => void control(true)}>Start saved strategy scope</button>
            <button type="button" className="button" disabled={busy} onClick={() => void control(false)}>Stop paper automation</button>
            <button type="button" className="button" disabled={busy || readiness?.kill_switch === true} onClick={() => void safetyControl("paper/kill-switch", { enabled: true })}>Activate kill switch</button>
            <button type="button" className="button" disabled={busy} onClick={() => void safetyControl("paper/monitor/tick")}>Run quote monitor</button>
            <button type="button" className="button" disabled={busy} onClick={() => void safetyControl("paper/strategy-monitor/tick")}>Run strategy exit monitor</button>
          </div>
          <div className="paper-tabs">
            <button className="button" disabled={busy || !automation || automation.enabled || validating || !eligible.length} onClick={() => void safetyControl("technical/multi-strategy/validation/run", { universes: [automation?.universe], modes: [...new Set(eligible.flatMap(strategy => strategy.modes))], source: "all", limit: null, chunk_size: 5 })}>Validate saved strategies</button>
            <button className="button" disabled={busy} onClick={() => void inspect(async () => setValidation(await read("technical/multi-strategy/validation/status")))}>Check validation progress</button>
            <button className="button" disabled={busy || readiness?.kill_switch !== true} onClick={() => void safetyControl("paper/kill-switch", { enabled: false })}>Release kill switch</button>
          </div>
          {validation != null && <DataTable label="Strategy validation" value={validation} />}
        </>}
        {busy && <p role="status">Updating paper tools…</p>}
        {notice && <p role="status">{notice}</p>}
        {actionError && <p role="alert" className="negative">{actionError}</p>}
      </section>
    </>
  );
}
