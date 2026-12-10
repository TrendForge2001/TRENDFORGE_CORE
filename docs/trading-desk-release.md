# Trading desk release

The Command Centre brings paper account capacity, blockers, market hours, connection health and basket progress onto one screen. Missing checks are shown as unavailable. The connection summary exposes only authentication status; broker controls retain the separate Kite unlock.

Basket scans now run in the server background. Closing a tab does not stop a scan. Progress and pause state are saved in the existing database. Resume requires the same completed session, membership revision and rule version. Paused jobs cannot send entries to paper, including when their final batch was already saved. Legacy batch access is blocked while a server job owns a scan.

Setup cards explain indicator failures and open chart-based trade plans. Capital, whole-share quantities and target/stop scenarios use recorded signal prices and the existing account cost model. These are estimates, not executable quotes or forecasts. Paper admission still independently checks live quotes and account controls.

Mobile navigation and position cards replace the narrow fixed sidebar and wide primary tables. The detailed ledger remains available on desktop.

This release preserves the latest Net Volume strategy, pivot entry checks, stops, risk sizing, market regime gates and account position limits from main. It adds no infrastructure or paid services. No broker order is submitted by the new features.

## Net Volume only

The active registry, scanner/backtest selectors and stock reports now use Net Volume only. Paper Trading selects the dedicated daily NIFTY 500 executor; weekly Net Volume remains available for research. Old catalog entries cannot open new positions. Recorded positions and historical plans remain readable for exits and accounting.

Enabling the Net Volume lane starts one durable daily basket scan and consumes its qualifying candidates through the existing quote, index regime, stop/target economics, risk sizing, position/cash and daily loss guards. This paper lane does not run the previous multi-strategy validation cycle. Stop blocks new entries while quote and strategy exits continue. An unconsumed deployment command may enable this lane only after authentication, verified storage and monitor checks pass.

A new v6 plan records the Net Volume strategy ID and NIFTY 500 scope. v4/v5 basket positions preserve their former identity and exits, including the v5 post-partial stop. The strategy exit monitor computes signed-volume inputs for both current and previous Net Volume positions.
