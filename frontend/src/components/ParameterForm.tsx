import { Form, Input, InputNumber, Segmented, Select, Skeleton, Typography } from "antd";
import { lazy, Suspense, useState } from "react";
import type { Parameters } from "../api/types";

const JsonEditor = lazy(() => import("./JsonEditor"));

interface Definition {
  key: string;
  label: string;
  help: string;
  min?: number;
  max?: number;
  step?: number;
}

export const BASIC: Definition[] = [
  { key: "temperature", label: "Temperature", help: "Lower is more predictable, higher is more varied", min: 0, max: 2, step: 0.1 },
  { key: "top_p", label: "Top P", help: "Only consider the most likely words up to this total probability", min: 0, max: 1, step: 0.05 },
  { key: "top_k", label: "Top K", help: "Only consider this many of the most likely words", min: 0, max: 1000 },
  { key: "num_ctx", label: "Context length", help: "Tokens the model can see at once. More needs more memory", min: 256, step: 1024 },
  { key: "num_predict", label: "Maximum output tokens", help: "Longest answer. 4,096 when empty", min: 1, step: 256 },
  { key: "repeat_penalty", label: "Repetition penalty", help: "Above 1 discourages repeated words", min: 0, max: 2, step: 0.05 },
];

export const ADVANCED: Definition[] = [
  { key: "min_p", label: "Min P", help: "Smallest probability relative to the best word", min: 0, max: 1, step: 0.05 },
  { key: "typical_p", label: "Typical P", help: "Locally typical sampling. 1 turns it off", min: 0, max: 1, step: 0.05 },
  { key: "repeat_last_n", label: "Repetition window", help: "Tokens checked for repetition. -1 uses the whole context", min: -1 },
  { key: "presence_penalty", label: "Presence penalty", help: "Discourages any word already used", min: -2, max: 2, step: 0.1 },
  { key: "frequency_penalty", label: "Frequency penalty", help: "Discourages words by how often they were used", min: -2, max: 2, step: 0.1 },
  { key: "seed", label: "Seed", help: "The same seed gives the same answer", min: 0 },
  { key: "num_keep", label: "Tokens to keep", help: "Prompt tokens kept when the context overflows", min: -1 },
  { key: "num_batch", label: "Batch size", help: "Prompt tokens processed at once", min: 32 },
  { key: "num_gpu", label: "GPU layers", help: "Layers placed on the GPU. 0 uses only the CPU", min: -1 },
  { key: "num_thread", label: "CPU threads", help: "Leave empty to let Ollama choose", min: 1 },
];

/** Drops empty fields, which mean "use Ollama's default". */
export function cleanParameters(values: Record<string, unknown> = {}): Parameters {
  return Object.fromEntries(
    Object.entries(values).filter(([, value]) => value != null && !(Array.isArray(value) && value.length === 0)),
  ) as Parameters;
}

/** Edits a system prompt and parameters. Must be inside a Form with `system_prompt` and `parameters`. */
export function ParameterForm({ contextLimit }: { contextLimit?: number | null }) {
  const form = Form.useFormInstance();
  const [view, setView] = useState("basic");
  const [json, setJson] = useState("");
  const [jsonError, setJsonError] = useState("");

  function change(next: string) {
    if (next === "json") {
      setJson(JSON.stringify(cleanParameters(form.getFieldValue("parameters")), null, 2));
      setJsonError("");
    }
    setView(next);
  }

  function editJson(text: string) {
    setJson(text);
    try {
      const value: unknown = JSON.parse(text || "{}");
      if (typeof value !== "object" || value === null || Array.isArray(value)) throw new Error();
      // Set every known field, so that a line removed from the JSON is removed from the form too.
      const blank = Object.fromEntries([...BASIC, ...ADVANCED].map(({ key }) => [key, undefined]));
      form.setFieldValue("parameters", { ...blank, stop: undefined, ...value });
      setJsonError("");
    } catch {
      setJsonError("This is not a valid JSON object. The last valid version is kept.");
    }
  }

  const fields = (definitions: Definition[], hidden: boolean) => (
    <div className="tiles" style={{ display: hidden ? "none" : undefined, columnGap: 16, rowGap: 0 }}>
      {definitions.map((item) => (
        <Form.Item key={item.key} name={["parameters", item.key]} label={item.label} extra={item.help}>
          <InputNumber
            min={item.min}
            max={item.key === "num_ctx" ? (contextLimit ?? undefined) : item.max}
            step={item.step ?? 1}
            placeholder="Default"
            style={{ width: "100%" }}
          />
        </Form.Item>
      ))}
    </div>
  );

  return (
    <>
      <Form.Item name="system_prompt" label="System prompt" extra="Instructions the model receives before every prompt">
        <Input.TextArea autoSize={{ minRows: 3, maxRows: 12 }} maxLength={50000} />
      </Form.Item>
      <Segmented
        value={view}
        onChange={change}
        style={{ marginBottom: 16 }}
        options={[
          { value: "basic", label: "Basic" },
          { value: "advanced", label: "Advanced" },
          { value: "json", label: "JSON" },
        ]}
      />
      {fields(BASIC, view !== "basic")}
      <div style={{ display: view === "basic" ? undefined : "none" }}>
        <Form.Item name={["parameters", "stop"]} label="Stop sequences" extra="The answer ends when the model writes one of these. Press Enter after each">
          <Select mode="tags" open={false} suffixIcon={null} placeholder="None" />
        </Form.Item>
      </div>
      {fields(ADVANCED, view !== "advanced")}
      {view === "json" && (
        <Suspense fallback={<Skeleton active />}>
          <JsonEditor value={json} onChange={editJson} />
          <Typography.Paragraph type={jsonError ? "danger" : "secondary"} style={{ marginTop: 8 }}>
            {jsonError || "Parameter names are the same as in an Ollama Modelfile."}
          </Typography.Paragraph>
        </Suspense>
      )}
    </>
  );
}
