import type { Candle } from "./model";

// Candle-signed volume, matching the Net Volume strategy (not order-flow delta).
export function netVolume(candle: Pick<Candle, "open" | "close" | "volume">): number | undefined {
  const { open, close, volume } = candle;
  if (volume == null || !Number.isFinite(volume) || volume < 0 || !Number.isFinite(open) || !Number.isFinite(close)) return undefined;
  return close > open ? volume : close < open ? -volume : 0;
}
