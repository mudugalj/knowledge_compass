// Replays a timed event stream (demo fixture or saved run) with its original rhythm.
import type { RunEvent } from "./types";
import demo from "./fixtures/demo-run.json";

export interface TimedEvent {
  at: number; // seconds since the run started
  event: RunEvent;
}

export interface DemoRecording {
  scope: string;
  question: string;
  model: string;
  events: TimedEvent[];
}

type RecordedEvent = RunEvent & { t: number };

export function demoRecording(): DemoRecording {
  const raw = demo as unknown as { scope: string; question: string; model: string; events: RecordedEvent[] };
  return {
    scope: raw.scope,
    question: raw.question,
    model: raw.model,
    events: raw.events.map(({ t, ...event }) => ({ at: t, event: event as RunEvent })),
  };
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
