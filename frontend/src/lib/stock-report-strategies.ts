import type { Catalog, StockReportHorizon } from "./model";

const netVolumeHorizons: Record<string, StockReportHorizon> = {
  tf_netvol_ema_rsi_pivot: "short_term",
  tf_netvol_long_term: "long_term",
};

export function reportStrategies(catalog: Catalog, horizon: StockReportHorizon) {
  return catalog.strategies.filter((item) => item.scanner && item.horizons.includes(horizon) &&
    (item.execution_profile?.interval === "1wk" && item.execution_profile?.pivot_period === "YEAR" ? horizon === "long_term" : (!netVolumeHorizons[item.strategy_id] || netVolumeHorizons[item.strategy_id] === horizon)));
}

export function reportStrategy(catalog: Catalog, horizon: StockReportHorizon, requested = "") {
  const options = reportStrategies(catalog, horizon);
  const preferred = [requested, catalog.stock_report_defaults?.[horizon]];
  return preferred.find((id) => options.some((item) => item.strategy_id === id)) ?? options[0]?.strategy_id ?? "";
}
