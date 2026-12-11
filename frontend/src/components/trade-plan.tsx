"use client";

import { useEffect, useState } from "react";
import { money, type Candle } from "@/lib/model";
import { useWorkspace } from "./workspace-state";
import { PriceChart } from "./price-chart";
import { Overlay } from "./ui/overlay";

export type TradePlanRow = { strategy_id?: string; pivot_extensions?: Record<string, number>; symbol: string; signal_close?: number; entry?: number; stop_reference?: number; exit?: number; final_exit?: number; target_name?: string; final_target_name?: string; reason?: string; status: string };
export default function TradePlan({ row, onClose }: { row: TradePlanRow; onClose: () => void }) {
  const { read } = useWorkspace();
  const [candles, setCandles] = useState<Candle[]>([]);
  const [error, setError] = useState("");
  const [estimate, setEstimate] = useState<{ quantity: number; entry_value_including_fees: number; profit_if_all_targets_fill: number; loss_if_initial_stop_fills: number; target_scenario_fees: number; target_scenario_slippage: number }>();
  const [estimateError, setEstimateError] = useState("");
  const entry = row.signal_close ?? row.entry;
  useEffect(() => {
    const controller = new AbortController();
    void read<{ candles: Candle[] }>(`workbench/candles/${encodeURIComponent(row.symbol)}?interval=1d`, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setCandles(result.candles); })
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    void read<typeof estimate>(`workbench/ema-pivot-basket/preview/${encodeURIComponent(row.symbol)}`, { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setEstimate(value); })
      .catch(failure => { if (!controller.signal.aborted) setEstimateError(failure.message); });
    return () => controller.abort();
  }, [read, row.symbol]);
  const levels = [{ label: "Signal close", price: entry, color: "#8faffb" }, { label: "Protective stop", price: row.stop_reference, color: "#fb818f" }, { label: row.target_name ?? "First target", price: row.exit, color: "#42dfae" }, ...(row.final_exit !== row.exit ? [{ label: row.final_target_name ?? "Final target", price: row.final_exit, color: "#69c8de" }] : [])].filter((level): level is { label: string; price: number; color: string } => typeof level.price === "number" && Number.isFinite(level.price));
  return <Overlay open onClose={onClose} title={`${row.symbol} · Trade plan`} description="Completed daily candles and the scan's recorded levels" side>
    <div className="plan-summary">{levels.map(level => <div key={level.label}><small>{level.label}</small><strong style={{ color: level.color }}>{money(level.price)}</strong></div>)}</div>
    {error ? <p role="alert" className="negative">{error}</p> : candles.length ? <PriceChart candles={candles} levels={levels} visible={row.strategy_id === "tf_netvol_long_term" ? ["EMA 50", "EMA 100"] : ["EMA 20", "EMA 50"]} interval="1d" /> : <p role="status">Loading completed price history…</p>}
    {row.pivot_extensions && <><h3>Fibonacci extension references</h3><p className="muted">R4–R6 / S4–S6 use 1.272×, 1.618× and 2× the completed-period range. These are reference levels, separate from the recorded exit targets.</p><div className="plan-summary">{Object.entries(row.pivot_extensions).map(([key, value]) => <div key={key}><small>{key}</small><strong>{money(value)}</strong></div>)}</div></>}
    <div className="plan-summary"><div><small>Risk per share before costs</small><strong>{entry != null && row.stop_reference != null ? money(entry - row.stop_reference) : "—"}</strong></div><div><small>First target room before costs</small><strong>{entry != null && row.exit != null ? money(row.exit - entry) : "—"}</strong></div></div>
    {estimate && <><h3>Signal-price scenarios · after modeled costs</h3><div className="plan-summary">{[["Estimated whole shares", estimate.quantity], ["Capital including entry fees", money(estimate.entry_value_including_fees)], ["If all targets fill", money(estimate.profit_if_all_targets_fill)], ["If initial stop fills", money(estimate.loss_if_initial_stop_fills)], ["Target scenario fees", money(estimate.target_scenario_fees)], ["Target scenario slippage", money(estimate.target_scenario_slippage)]].map(([label, value]) => <div key={String(label)}><small>{label}</small><strong>{value}</strong></div>)}</div></>}
    {estimateError && <p className="warning">Cost estimate unavailable: {estimateError}</p>}
    <p className="muted">Scenarios assume the recorded signal price and full configured allocation; they do not reserve capital or predict returns. These are signal-time levels, not an executable quote. Final quantity, fees, slippage and available capital are checked again before paper entry.</p>
    {row.reason && <p className="warning">{row.reason}</p>}
  </Overlay>;
}
