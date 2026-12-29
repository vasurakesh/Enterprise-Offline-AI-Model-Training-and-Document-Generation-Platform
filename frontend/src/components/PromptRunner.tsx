import { Alert, Button, Card, Input, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { generate, type GenerationStats } from "../api/generate";
import { number } from "../format";

export interface Run {
  text: string;
  thinking: string;
  stats: GenerationStats | null;
  error: string;
  running: boolean;
}

const EMPTY: Run = { text: "", thinking: "", stats: null, error: "", running: false };

/** Runs prompts on one model. Leaving the page stops the generation. */
export function useRun(modelId: number) {
  const [run, setRun] = useState<Run>(EMPTY);
  const abort = useRef<AbortController>(null);
  const client = useQueryClient();
  useEffect(() => () => abort.current?.abort(), []);

  async function start(prompt: string) {
    abort.current?.abort();
    const controller = (abort.current = new AbortController());
    const update = (change: (old: Run) => Partial<Run>) => {
      if (abort.current === controller) setRun((old) => ({ ...old, ...change(old) }));
    };
    setRun({ ...EMPTY, running: true });
    try {
      for await (const event of generate(modelId, { prompt }, controller.signal)) {
        if (event.type === "done") update(() => ({ stats: event }));
        else if (event.type === "error") update(() => ({ error: event.detail }));
        else {
          const field = event.type === "token" ? "text" : "thinking";
          update((old) => ({ [field]: old[field] + event.text }));
        }
      }
      void client.invalidateQueries({ queryKey: ["dashboard"] });
    } catch (error) {
      if (!controller.signal.aborted) update(() => ({ error: (error as Error).message }));
    } finally {
      update(() => ({ running: false }));
    }
  }
  return { run, start, stop: () => abort.current?.abort() };
}

export function RunOutput({ run }: { run: Run }) {
  return (
    <>
      {run.thinking && (
        <details>
          <summary>Reasoning</summary>
          <Typography.Paragraph type="secondary" className="output" style={{ minHeight: 0 }}>
            {run.thinking}
          </Typography.Paragraph>
        </details>
      )}
      <div className="output" aria-live="polite" aria-busy={run.running}>
        {run.text || (
          <Typography.Text type="secondary">
            {run.running ? "Waiting for the first word. Loading a model can take a while." : "The answer appears here."}
          </Typography.Text>
        )}
      </div>
      {run.error && <Alert type="error" showIcon title={run.error} />}
      {run.stats && (
        <Typography.Text type="secondary">
          {number(run.stats.output_tokens)} tokens at {number(run.stats.tokens_per_second, 1)} tokens/s, first word after{" "}
          {number((run.stats.first_token_ms ?? 0) / 1000, 2)} s
        </Typography.Text>
      )}
    </>
  );
}

export function PromptBox(props: { running: boolean; onRun: (prompt: string) => void; onStop: () => void }) {
  const [prompt, setPrompt] = useState("");
  return (
    <div className="stack" style={{ gap: 8 }}>
      <Input.TextArea
        aria-label="Prompt"
        value={prompt}
        onChange={(event) => setPrompt(event.target.value)}
        autoSize={{ minRows: 3, maxRows: 10 }}
        placeholder="Write a prompt, for example: Draft a short formal letter that confirms a meeting."
        maxLength={100000}
      />
      <div>
        {props.running ? (
          <Button onClick={props.onStop}>Stop</Button>
        ) : (
          <Button type="primary" disabled={!prompt.trim()} onClick={() => props.onRun(prompt)}>
            Run prompt
          </Button>
        )}
      </div>
    </div>
  );
}

export function PromptRunner({ modelId }: { modelId: number }) {
  const { run, start, stop } = useRun(modelId);
  return (
    <div className="stack">
      <PromptBox running={run.running} onRun={(prompt) => void start(prompt)} onStop={stop} />
      <Card size="small">
        <RunOutput run={run} />
      </Card>
    </div>
  );
}
