// Replays a timed event stream (a saved run) with its original rhythm.
import type { RunEvent } from "./types";
export interface TimedEvent {
  at: number; // seconds since the run started
  event: RunEvent;
}

/**
 * Plays events in order. Gaps are compressed so very short steps stay visible and very long ones
 * (minutes of model time in a saved run) do not make people wait: each gap is clamped to `maxGap` seconds.
 * Returns a stop function.
 */
export function play(
  events: TimedEvent[],
  onEvent: (event: RunEvent) => void,
  { speed = 1, maxGap = 1.6, minGap = 0.05 }: { speed?: number; maxGap?: number; minGap?: number } = {},
): () => void {
  const timers: number[] = [];
  let clock = 0;
  let previous = 0;
  for (const item of events) {
    const gap = Math.max(0, item.at - previous);
    previous = item.at;
    clock += gap === 0 ? 0 : Math.min(maxGap, Math.max(minGap, gap)) / speed;
    timers.push(window.setTimeout(() => onEvent(item.event), clock * 1000));
  }
  return () => timers.forEach((t) => window.clearTimeout(t));
}
