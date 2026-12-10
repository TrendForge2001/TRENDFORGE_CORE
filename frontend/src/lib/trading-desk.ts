/** Shared read models. Missing evidence is never represented as a healthy state. */
export type DeskPosition = {
  symbol: string; quantity: number; average_price?: number; entry_price?: number;
  ltp?: number; last_price?: number; unrealized_pnl?: number; pnl?: number;
  stoploss?: number; target_price?: number; target2?: number; strategy_name?: string;
};
export type DeskBook = {
  portfolio: { positions: DeskPosition[]; realized_pnl: number; unrealized_pnl: number };
  checked_at?: string;
};
export type DeskAutomation = {
  enabled: boolean; phase: string; worker_running: boolean; blockers: string[];
  resume_required?: boolean; target_strategy_ids?: string[] | null;
  account_policy?: { capital?: number; max_open_positions?: number; max_capital_per_trade_percent?: number };
  basket_handoff?: { status: string; candidate_count?: number; opened_count?: number; rejections?: { symbol: string; reasons: string[] }[] } | null;
};
export type DeskReadiness = { kill_switch?: boolean; automatic_monitor?: { running?: boolean; last_error?: string; last_success_at?: string; quote_issues?: Record<string, string> }; entry_storage_policy?: { entry_allowed?: boolean } };
export type DeskSession = { checked_at: string; market_open: boolean; entry_window_open: boolean; next_entry_at?: string; entry_hours: string };
export type BasketScope = { basket_policy_version?: string; count: number; page_size: number; revision: string; candle_at: string; stale_membership: boolean };
export type BasketJob = { run_id?: string; status: string; offset: number; scope?: BasketScope; send_to_paper?: boolean; error?: string | null; updated_at?: string };
export const jobActive = (job?: BasketJob) => !!job && ["queued", "running"].includes(job.status);
const messages: Record<string, string> = {
  maximum_open_positions_reached: "All position slots are occupied. Wait for a position to close.",
  maximum_daily_loss_reached: "The daily loss limit is reached. New entries are blocked.",
  maximum_daily_entries_reached: "The daily entry allowance is used up.",
  paper_kill_switch_active: "The kill switch is active. Review Paper Trading controls.",
  paper_quote_monitor_not_running: "The quote monitor is offline. Entries need a running monitor.",
  paper_quote_monitor_error: "The quote monitor needs attention. Check data health.",
  paper_trading_disabled: "Paper trading is disabled.",
  paper_auto_entry_disabled: "Automatic paper entry is disabled.",
  fresh_kite_quote_unavailable: "Waiting for a fresh Kite quote.",
  outside_nse_entry_window: "Waiting for the next market entry window.",
  position_already_open: "This stock already has an open position.",
  symbol_already_traded_today: "This stock has already been traded today.",
  target_does_not_cover_modeled_costs: "Target room does not cover modeled trading costs.",
  basket_rules_changed_rescan_required: "These results use older rules. Start a fresh basket scan.",
  no_candidates: "No stocks passed every entry check in this scan.",
  incomplete_scan_coverage: "Too much stock data was unavailable. Complete a fresh scan.",
  signal_expired: "The completed candle session changed. Start a fresh scan.",
};
export function explain(reason: string) { return messages[reason] ?? reason.replaceAll("_", " "); }
export function entryState(auto?: DeskAutomation, session?: DeskSession, ready?: DeskReadiness) {
  if (!auto || !ready || !session) return { label: "Status unavailable", tone: "neutral", detail: "One or more health checks could not be loaded. Refresh before relying on entry status." };
  if (ready.kill_switch === true) return { label: "Entries stopped", tone: "danger", detail: explain("paper_kill_switch_active") };
  if (ready.kill_switch !== false || ready.entry_storage_policy?.entry_allowed !== true) return { label: "Risk checks need attention", tone: "danger", detail: "Verified storage and a clear kill switch are required before new entries." };
  if (!auto.enabled) return { label: "Automation off", tone: "warning", detail: auto.resume_required ? "Deployment preserved the book. Review and resume your saved strategy scope." : "Start a strategy scope in Paper Trading when ready." };
  if (!auto.worker_running || !ready.automatic_monitor?.running) return { label: "Monitor needs attention", tone: "danger", detail: "Check Paper Trading readiness before expecting entries." };
  if (auto.blockers.length) return { label: "Waiting for entry capacity", tone: "warning", detail: explain(auto.blockers[0]) };
  if (!session.entry_window_open) return { label: "Waiting for market hours", tone: "neutral", detail: `New entries run ${session.entry_hours}. Existing positions remain monitored.` };
  return { label: "Ready for qualifying entries", tone: "positive", detail: "Signals still need fresh quotes, valid trade plans and account admission." };
}
