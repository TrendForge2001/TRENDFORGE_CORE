"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ArrowUpRight, RefreshCw, Activity, ShieldCheck, Wallet, Radar } from "lucide-react";
import { money, human } from "@/lib/model";
import { entryState, explain, jobActive, type DeskBook, type DeskAutomation, type DeskReadiness, type DeskSession, type BasketJob } from "@/lib/trading-desk";
import { useWorkspace, running } from "./workspace-state";

export default function CommandCentre() {
  const { read, jobs, regime } = useWorkspace();
  const [book, setBook] = useState<DeskBook>();
  const [auto, setAuto] = useState<DeskAutomation>();
  const [ready, setReady] = useState<DeskReadiness>();
  const [session, setSession] = useState<DeskSession>();
  const [basket, setBasket] = useState<BasketJob>();
  const [kite, setKite] = useState<{ authenticated?: boolean }>();
  const [errors, setErrors] = useState<string[]>([]);
  const [checked, setChecked] = useState("");
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    setBusy(true);
    const paths = ["paper/trade-reports?period=daily", "paper/automation", "paper/readiness", "workbench/session", "workbench/ema-pivot-basket/jobs", "workbench/connection"];
    const result = await Promise.allSettled(paths.map(path => read(path, { signal })));
    if (signal?.aborted) return;
    const value = (index: number) => result[index].status === "fulfilled" ? (result[index] as PromiseFulfilledResult<unknown>).value : undefined;
    setBook(value(0) as DeskBook); setAuto(value(1) as DeskAutomation); setReady(value(2) as DeskReadiness);
    setSession(value(3) as DeskSession); setBasket(value(4) as BasketJob); setKite(value(5) as { authenticated?: boolean });
    setErrors(result.flatMap((item, index) => item.status === "rejected" ? [`${["Paper book", "Automation", "Risk controls", "Market session", "Basket jobs", "Kite connection"][index]}: ${item.reason?.message ?? "Unavailable"}`] : []));
    setChecked(new Date().toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" })); setBusy(false);
  }, [read]);
  useEffect(() => {
    const controller = new AbortController(); let timer: ReturnType<typeof setTimeout>;
    const poll = async () => { await refresh(controller.signal); if (!controller.signal.aborted) timer = setTimeout(poll, 30000); };
    void poll(); return () => { controller.abort(); clearTimeout(timer); };
  }, [refresh]);
  const base = entryState(auto, session, ready);
  const state = base.tone === "danger" ? base : !kite ? { label: "Connection check unavailable", tone: "neutral", detail: "The Kite status check could not be loaded. Review connection health." } : kite.authenticated !== true ? { label: "Kite connection needs attention", tone: "warning", detail: "Review the daily access token and authenticate market data before expecting entries." } : base;
  const positions = book?.portfolio.positions ?? [];
  const capital = auto?.account_policy?.capital;
  const committed = positions.reduce((sum, position) => sum + position.quantity * (position.average_price ?? position.entry_price ?? 0), 0);
  const slots = auto?.account_policy?.max_open_positions;
  const currency = (value?: number) => value == null ? "—" : money(value);
  const activeJobs = jobs.filter(running);
  return <>
    <header className="page-heading desk-heading"><div><span className="desk-eyebrow">YOUR TRADING DAY</span><h1>Command Centre</h1><p>Capital, connections and the next decision. All in one place.</p></div><button className="button" disabled={busy} onClick={() => void refresh()}><RefreshCw size={14} />{busy ? "Refreshing…" : "Refresh"}</button></header>
    <section className={`desk-hero tone-${state.tone}`} aria-label="Entry readiness"><div><span className="desk-eyebrow">PAPER EXECUTION</span><h2>{state.label}</h2><p>{state.detail}</p><Link href="/paper" className="button primary">Review paper workspace <ArrowUpRight size={14} /></Link></div><div className="desk-market"><Activity size={26} /><strong>{session ? session.market_open ? "Market open" : "Market closed" : "Session unavailable"}</strong><span>NIFTY 50 · {regime.label}</span><small>{session?.entry_hours ?? "Entry hours unavailable"}</small></div></section>
    {errors.length > 0 && <div className="banner danger" role="alert"><strong>Some information is unavailable</strong><ul>{errors.map(error => <li key={error}>{error}</li>)}</ul></div>}
    <section className="desk-metrics" aria-label="Account overview">
      {[{ title: "Paper capital", value: currency(capital), detail: "Configured account capital", icon: Wallet }, { title: "Capital deployed", value: book ? currency(committed) : "—", detail: capital && book ? `${(committed / capital * 100).toFixed(1)}% of configured capital` : "Awaiting paper book", icon: Radar }, { title: "Position slots", value: book && slots != null ? `${positions.length} / ${slots}` : "—", detail: slots != null && book ? `${Math.max(0, slots - positions.length)} slots available` : "Capacity unavailable", icon: ShieldCheck }, { title: "Open P&L", value: currency(book?.portfolio.unrealized_pnl), detail: "Unrealised paper result", icon: Activity }].map(({ title, value, detail, icon: Icon }) => <article className="desk-metric" key={title}><div><span>{title}</span><Icon size={17} /></div><strong>{value}</strong><small>{detail}</small></article>)}
    </section>
    <div className="desk-columns"><section className="panel desk-panel"><div className="section-line"><h2>What needs your attention</h2><span className="small-tag">Next actions</span></div>
      <Link className="desk-action" href="/kite"><span className={`health-dot ${kite?.authenticated === true ? "positive" : "warning"}`} /><div><strong>Kite {kite == null ? "status unavailable" : kite.authenticated ? "connected" : "needs attention"}</strong><p>{kite?.authenticated ? "Authentication checked. Quote freshness is checked separately before every entry." : "Review the daily access token and connection diagnostics."}</p></div><ArrowUpRight size={16} /></Link>
      <Link className="desk-action" href="/strategy-basket"><Radar size={19} /><div><strong>{jobActive(basket) ? "Basket scan is running" : basket?.status === "paused" ? "Basket scan paused" : basket?.status === "failed" ? "Basket scan needs attention" : "Find your next setup"}</strong><p>{basket?.scope ? `${basket.offset} / ${basket.scope.count} stocks · ${human(basket.status)}` : "Queue a scan that continues after you close this page."}</p></div><ArrowUpRight size={16} /></Link>
      {(auto?.blockers ?? []).map(blocker => <Link key={blocker} className="desk-action" href="/paper"><ShieldCheck size={19} /><div><strong>{human(blocker)}</strong><p>{explain(blocker)}</p></div><ArrowUpRight size={16} /></Link>)}
      {ready?.automatic_monitor?.last_error && <p className="negative">The quote monitor reported an error. Open Paper Trading readiness.</p>}
    </section><section className="panel desk-panel"><div className="section-line"><h2>Open positions</h2><Link href="/paper">View book →</Link></div>{!book ? <p className="muted">Paper book unavailable.</p> : !positions.length ? <div className="desk-empty"><Wallet size={28} /><strong>Your paper book is clear</strong><p>Qualifying entries appear here after account admission.</p></div> : positions.map(position => <article className="desk-position" key={position.symbol}><div><strong>{position.symbol}</strong><small>{position.strategy_name ?? "Paper position"}</small></div><div><strong>{currency(position.unrealized_pnl ?? position.pnl)}</strong><small>{position.quantity} shares · {currency(position.ltp ?? position.last_price)}</small></div></article>)}</section></div>
    <section className="panel desk-panel"><div className="section-line"><h2>Research activity</h2><Link href="/runs">Audit & exports →</Link></div>{activeJobs.length ? activeJobs.slice(0, 4).map(job => <div className="desk-position" key={job.batch_id}><strong>{job.stock_list} · {human(job.kind)}</strong><span>{human(job.phase ?? job.status)}</span></div>) : <p className="muted">No active research jobs. Your basket scan has its own background progress above.</p>}</section>
    <p className="desk-updated">Last attempted refresh: {checked || "Loading…"} IST · Unavailable checks are shown explicitly.</p>
  </>;
}
