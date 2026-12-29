import { send } from "./client";
import type { Parameters } from "./types";

export interface GenerationStats {
  prompt_tokens: number;
  output_tokens: number;
  tokens_per_second: number | null;
  first_token_ms: number | null;
  total_ms: number;
}

export type GenerationEvent =
  | { type: "token" | "thinking"; text: string }
  | ({ type: "done" } & GenerationStats)
  | { type: "error"; detail: string };

/** Splits a byte stream into JSON lines. A line can arrive in several pieces. */
export async function* readLines(stream: ReadableStream<Uint8Array>): AsyncGenerator<GenerationEvent> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let pending = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      pending += decoder.decode(value, { stream: !done });
      const lines = pending.split("\n");
      pending = lines.pop() ?? "";
      for (const line of lines) if (line) yield JSON.parse(line) as GenerationEvent;
      if (done) return;
    }
  } finally {
    await reader.cancel().catch(() => undefined);
  }
}

export async function* generate(
  modelId: number,
  body: { prompt: string; system_prompt?: string; parameters?: Parameters },
  signal: AbortSignal,
) {
  const response = await send("POST", `/models/${modelId}/generate/`, {
    body: JSON.stringify(body),
    headers: { "Content-Type": "application/json" },
    signal,
  });
  yield* readLines(response.body!);
}
