"use client";

import { DataTable, Facts } from "./ui/data-table";
import { useEffect, useState, type FormEvent } from "react";
import { useWorkspace } from "./workspace-state";

type Row = Record<string, unknown>;
type Account = { authenticated: boolean; status: string; diagnostic?: {message?: string}; holdings?: Row[]; positions?: {net: Row[]; day: Row[]}; orders?: Row[]; margins?: Row };
type Review = { intent_id: string; side: string; variety: "regular" | "amo"; symbol: string; quantity: number; limit_price: string; max_order_value: string; expires_at: string };
type Receipt = { status: string; broker_order_id?: string; reason?: string; tag?: string };

export default function KiteWindow() {
  const { read } = useWorkspace();
  const [unlock, setUnlock] = useState("");
  const [account, setAccount] = useState<Account>();
  const [book, setBook] = useState("Holdings");
  const [draft, setDraft] = useState<Review>();
  const [receipt, setReceipt] = useState<Receipt>();
  const [confirmed, setConfirmed] = useState(false);
  const [details, setDetails] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function lock() {
    setUnlock(""); setAccount(undefined); setDraft(undefined);
    setReceipt(undefined); setDetails(undefined); setConfirmed(false);
  }
  useEffect(() => {
    if (!unlock) return;
    const expiry = Number(unlock.split(":")[1]) * 1000;
    const timer = setTimeout(lock, Math.max(0, expiry - Date.now()));
    return () => clearTimeout(timer);
  }, [unlock]);

  const headers = (token = unlock) => ({ "X-TrendForge-Kite-Unlock": token });
  async function action(work: () => Promise<void>) {
    setBusy(true); setError("");
    try { await work(); }
    catch (failure) {
      const message = failure instanceof Error ? failure.message : "Kite request failed.";
      if (message === "Unlock the Kite window again") lock();
      setError(message);
    } finally { setBusy(false); }
  }
  function unlockWindow(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const password = new FormData(form).get("password");
    form.reset();
    void action(async () => {
      const result = await read<{unlock: string}>("workspace/kite/manual/unlock", {
        method: "POST", body: JSON.stringify({ password }),
      });
      setUnlock(result.unlock);
      setAccount(await read<Account>("workspace/kite-session", { headers: headers(result.unlock) }));
    });
  }
  function reviewOrder(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setDraft(undefined); setReceipt(undefined); setConfirmed(false);
    void action(async () => setDraft(await read<Review>("workspace/kite/manual/review", {
      method: "POST", headers: headers(), body: JSON.stringify({ unlock, order: {
        symbol: String(form.get("symbol")).trim().toUpperCase(), side: form.get("side"),
        quantity: Number(form.get("quantity")), limit_price: form.get("limit_price"), variety: form.get("variety"),
      } }),
    })));
  }
  function submitOrder() {
    if (!confirmed || !draft || busy) return;
    setConfirmed(false);
    void action(async () => {
      const result = await read<Receipt>("workspace/kite/manual/submit", {
        method: "POST", headers: headers(), body: JSON.stringify({
          unlock, intent_id: draft.intent_id, confirmed: true,
        }),
      });
      setReceipt(result); setDraft(undefined);
    });
  }
  function inspect(path: string) {
    setDetails(undefined);
    void action(async () => setDetails(await read(path, { headers: headers() })));
  }
  function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setDetails(undefined);
    void action(async () => setDetails(await read("workspace/kite/order-preview", {
      method: "POST", headers: headers(), body: JSON.stringify({
        symbol: String(form.get("symbol")).trim().toUpperCase(), side: form.get("side"),
        product: form.get("product"), quantity: Number(form.get("quantity")),
        stoploss: Number(form.get("stoploss")), target: Number(form.get("target")),
      }),
    })));
  }
  const rows = book === "Holdings" ? account?.holdings : book === "Orders" ? account?.orders
    : book === "Net positions" ? account?.positions?.net : account?.positions?.day;
  return <>
    <header className="page-heading"><div><h1>Kite Connection</h1><p>Broker account, diagnostics and reviewed live orders.</p></div></header>
    {error && <p role="alert" className="negative">{error}</p>}
    {!unlock ? <form className="panel streak-catalog" onSubmit={unlockWindow}>
      <label>Kite window password <input name="password" type="password" autoComplete="current-password" required maxLength={2048} /></label>
      <div><button className="button primary" disabled={busy}>Unlock Kite window</button></div>
    </form> : <>
      <section className="panel streak-catalog">
        <Facts label="Kite session" rows={[
          ["Session", account?.status ?? "Unavailable"],
          ["Authentication", account?.authenticated ? "Authenticated" : account?.diagnostic?.message ?? "Unavailable"],
        ]} />
        <div className="paper-tabs">
          <button className="button" disabled={busy} onClick={() => void action(async () => setAccount(await read<Account>("workspace/kite-session", { headers: headers() })))}>Refresh Kite session</button>
          <button className="button" disabled={busy} onClick={() => inspect("workspace/kite-network-readiness?probe=true")}>Check outbound IP</button>
          <button className="button" disabled={busy} onClick={() => inspect("workspace/kite-trading-readiness?probe_quotes=true&probe_history=true")}>Check Kite trading readiness</button>
          <button className="button" disabled={busy} onClick={lock}>Lock Kite window</button>
        </div>
        <details><summary>Order preview</summary>
          <form className="tf-native-form" onSubmit={preview}>
            <label>NSE symbol <input name="symbol" required /></label>
            <label>Direction <select name="side"><option>BUY</option><option>SHORT</option></select></label>
            <label>Product <select name="product"><option>CNC</option><option>MIS</option></select></label>
            <label>Quantity <input name="quantity" type="number" min={1} step={1} defaultValue={1} required /></label>
            <label>Stop price <input name="stoploss" type="number" min=".01" step="any" required /></label>
            <label>Target price <input name="target" type="number" min=".01" step="any" required /></label>
            <div><button className="button" disabled={busy}>Preview with fresh quote</button></div>
          </form>
        </details>
        {details != null && <DataTable label="Kite diagnostics" value={details} />}
      </section>
      <section className="panel streak-catalog">
        <h2>Manual live order</h2><p>NSE delivery limit orders. AMO runs 16:00–08:58 IST, with maintenance from 01:00–05:30 IST.</p>
        <form className="tf-native-form" onSubmit={reviewOrder}>
          <label>NSE symbol <input name="symbol" required maxLength={30} /></label>
          <label>Order session <select name="variety">
            <option value="regular">Regular session</option>
            <option value="amo">After Market (AMO)</option>
          </select></label>
          <label>Side <select name="side"><option>BUY</option><option>SELL</option></select></label>
          <label>Order quantity <input name="quantity" type="number" min={1} max={1000000} defaultValue={1} required /></label>
          <label>Limit price (₹) <input name="limit_price" type="number" min=".0001" step="any" required /></label>
          <div><button className="button" disabled={busy}>Review live order</button></div>
        </form>
        {draft && <div className="tf-native-form">
          <strong>{draft.variety === "amo" ? "AMO" : "Regular"} · {draft.side} {draft.quantity} {draft.symbol} at ₹{draft.limit_price} · ₹{draft.max_order_value} order value</strong>
          <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I confirm this live order</label>
          <div><button className="button primary" disabled={busy || !confirmed} onClick={submitOrder}>Submit live order</button></div>
        </div>}
        {receipt && <div role="status">
          <p>Order {receipt.status.replaceAll("_", " ")} {receipt.broker_order_id && "· Kite ID " + receipt.broker_order_id} {receipt.reason && "· " + receipt.reason}</p>
          {["submitting", "unknown"].includes(receipt.status) && <p className="warning">Check Kite’s order book before submitting another order.</p>}
        </div>}
      </section>
      <section className="panel streak-catalog">
        <label>Account view <select value={book} onChange={event => setBook(event.target.value)}>
          {["Holdings", "Net positions", "Day positions", "Orders", "Margins"].map(name => <option key={name}>{name}</option>)}
        </select></label>
        {book === "Margins" ? <DataTable label="Kite margins" value={account?.margins} />
        : rows?.length ? <div className="table-scroll"><table>
          <thead><tr>{["Symbol", "Quantity", "Price", "P&L / Status"].map(label => <th key={label}>{label}</th>)}</tr></thead>
          <tbody>{rows.map((row, i) => <tr key={i}>
            <td>{String(row.tradingsymbol ?? "—")}</td><td>{String(row.quantity ?? "—")}</td>
            <td>{String(row.average_price || row.price || "—")}</td><td>{String(row.status ?? row.pnl ?? "—")}</td>
          </tr>)}</tbody>
        </table></div> : <p>No records available.</p>}
      </section>
    </>}
  </>;
}
