"use client";

import { DataTable } from "./ui/data-table";
import { useState, type FormEvent } from "react";
import { downloadCore, useWorkspace } from "./workspace-state";

const root = "institutional/big-shark";
type Evidence = Record<string, unknown>;
type Snapshot = { signals?: Evidence[]; snapshot_id?: string };

export default function InstitutionalData() {
  const { read } = useWorkspace();
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [source, setSource] = useState("NSE_BULK");
  const [metric, setMetric] = useState("quantity");
  const [aliases, setAliases] = useState("{}");
  const [horizon, setHorizon] = useState("short_term");
  const [symbols, setSymbols] = useState("");
  const [enabled, setEnabled] = useState(false);
  const [detail, setDetail] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(action: () => Promise<void>) {
    setBusy(true); setError("");
    try { await action(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Institutional request failed."); }
    finally { setBusy(false); }
  }
  async function loadSnapshot() {
    setSnapshot(await read<Snapshot>(`${root}?horizon=${horizon}`));
  }
  function feed(path: string, method: string, extra = {}) {
    void run(async () => setDetail(await read(`${root}/${path}`, {
      method, body: JSON.stringify({ source, metric, investor_aliases: JSON.parse(aliases), ...extra }),
    })));
  }
  function importFile(event: FormEvent<HTMLFormElement>, trades: boolean) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    form.set("metric", metric);
    if (trades) {
      form.set("source", source);
      form.set("investor_aliases", aliases);
    }
    void run(async () => {
      setDetail(await read(`${root}/${trades ? "trades/import" : "import"}`, { method: "POST", body: form }));
      await loadSnapshot();
    });
  }
  return <>
    <header className="page-heading"><div><h1>Institutional Data</h1><p>Import private disclosures, refresh public sources and inspect stock activity.</p></div></header>
    {error && <p role="alert" className="negative">{error}</p>}
    <section className="panel streak-catalog">
      <h2>Public sources</h2>
      <div className="tf-native-form">
        <label>Feed <select value={source} onChange={event => setSource(event.target.value)}><option>NSE_BULK</option><option>NSE_BLOCK</option></select></label>
        <label>Compare by <select value={metric} onChange={event => setMetric(event.target.value)}><option value="quantity">Shares</option><option value="value">Value</option></select></label>
        <label>Investor aliases (JSON) <textarea rows={3} value={aliases} onChange={event => setAliases(event.target.value)} /></label>
        <label><input type="checkbox" checked={enabled} onChange={event => setEnabled(event.target.checked)} /> Refresh feed daily</label>
      </div>
      <div className="paper-tabs">
        <button className="button" disabled={busy} onClick={() => void run(async () => {
          const state = await read<{config?: {enabled: boolean; source: string; metric: string; aliases: Evidence}}>(root + "/sources");
          setDetail(state);
          if (state.config) {
            setEnabled(state.config.enabled); setSource(state.config.source);
            setMetric(state.config.metric); setAliases(JSON.stringify(state.config.aliases));
          }
        })}>Check source status</button>
        <button className="button" disabled={busy} onClick={() => feed("sources/refresh", "POST", { snapshot_id: snapshot?.snapshot_id })}>Fetch latest data</button>
        <button className="button" disabled={busy} onClick={() => feed("sources/config", "PUT", { enabled })}>Save source settings</button>
      </div>
    </section>
    <section className="panel streak-catalog">
      <h2>Private imports</h2>
      <form className="tf-native-form" onSubmit={event => importFile(event, false)}>
        <label>Portfolio workbook <input type="file" name="file" accept=".xlsx" required /></label>
        <label>Reporting period <input name="reporting_period" /></label>
        <label>Symbol mapping (JSON) <textarea name="symbol_map" defaultValue="{}" /></label>
        <div><button className="button" disabled={busy}>Import workbook</button></div>
      </form>
      <form className="tf-native-form" onSubmit={event => importFile(event, true)}>
        <label>Trade disclosures CSV <input type="file" name="file" accept=".csv" required /></label>
        <label>Period start <input name="period_start" type="date" /></label>
        <label>Period end <input name="period_end" type="date" /></label>
        <div><button className="button" disabled={busy}>Import disclosures</button></div>
      </form>
      <div className="paper-tabs">
        <button className="button" disabled={busy} onClick={() => void run(() => downloadCore(root + "/trades/template", "Big_Shark_Trades_Template.csv"))}>Download CSV template</button>
        <button className="button" disabled={busy} onClick={() => void run(() => downloadCore(root + "/workbook", "Big_Shark_Portfolio.xlsx"))}>Download portfolio workbook</button>
      </div>
    </section>
    <section className="panel streak-catalog">
      <h2>Stock activity</h2>
      <label>Trading horizon <select value={horizon} onChange={event => {setHorizon(event.target.value); setSnapshot(undefined);}}>
        <option value="short_term">Short term</option><option value="long_term">Long term</option>
      </select></label>
      <div><button className="button" disabled={busy} onClick={() => void run(loadSnapshot)}>View activity</button></div>
      {snapshot?.snapshot_id && <form className="tf-native-form" onSubmit={event => {
        event.preventDefault();
        void run(async () => setSnapshot(await read<Snapshot>(root + "/confirm", {
          method: "POST", body: JSON.stringify({
            snapshot_id: snapshot.snapshot_id, horizon,
            symbols: symbols.split(",").map(symbol => symbol.trim().toUpperCase()).filter(Boolean),
          }),
        })));
      }}>
        <label>Symbols for daily confirmation (up to 5, comma-separated)
          <input value={symbols} onChange={event => setSymbols(event.target.value)} required />
        </label>
        <div><button className="button" disabled={busy || symbols.split(",").length > 5}>Check daily confirmation</button></div>
      </form>}
      {!!snapshot?.signals?.length && <div className="table-scroll"><table>
        <thead><tr>{["Stock", "Activity signal", "Technical confirmation", "Data coverage", "Disclosure time", "Combined rating"].map(label => <th key={label}>{label}</th>)}</tr></thead>
        <tbody>{snapshot.signals.map((row, index) => <tr key={index}>
          {[row.symbol, row.signal, (row.rating_evidence as Evidence | undefined)?.technical_state, row.data_coverage, row.disclosure_time, row.stock_rating].map((value, column) => <td key={column}>{String(value ?? "—")}</td>)}
        </tr>)}</tbody>
      </table></div>}
      {snapshot && !snapshot.signals?.length && <p>No disclosed activity in this snapshot.</p>}
      {detail != null && <details open><summary>Source or import result</summary><DataTable label="Source or import result" value={detail} /></details>}
    </section>
  </>;
}
