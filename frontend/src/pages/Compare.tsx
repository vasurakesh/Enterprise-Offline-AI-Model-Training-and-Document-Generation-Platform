import { Alert, Card, Select, Table } from "antd";
import { useSearchParams } from "react-router";
import { useModel, useModels } from "../api/hooks";
import type { ModelDetail } from "../api/types";
import { ORIGIN_LABEL, PageHeader } from "../components/common";
import { PromptBox, RunOutput, useRun } from "../components/PromptRunner";
import { bytes, number } from "../format";

const id = (value: string | null) => (value && /^\d+$/.test(value) ? Number(value) : null);

export function ComparePage() {
  const [params, setParams] = useSearchParams();
  const a = id(params.get("a"));
  const b = id(params.get("b"));
  const models = useModels();
  const picker = (key: "a" | "b", value: number | null) => (
    <Select
      aria-label={key === "a" ? "First model" : "Second model"}
      placeholder="Choose a model"
      value={models.data ? value : null}
      showSearch={{ optionFilterProp: "label" }}
      style={{ width: "100%" }}
      onChange={(next) => {
        params.set(key, String(next));
        setParams(params, { replace: true });
      }}
      options={models.data?.filter((m) => m.kind === "runtime" && m.is_present).map((m) => ({ value: m.id, label: m.name }))}
    />
  );
  return (
    <div className="stack">
      <PageHeader title="Compare models" note="Compare settings, then run one prompt on both" />
      <div className="halves">
        {picker("a", a)}
        {picker("b", b)}
      </div>
      {a !== null && b !== null && a !== b ? (
        <Comparison key={`${a}-${b}`} a={a} b={b} />
      ) : (
        <Alert type="info" showIcon title="Choose two different models." />
      )}
    </div>
  );
}

const ROWS: [string, (model: ModelDetail) => string][] = [
  ["Origin", (m) => ORIGIN_LABEL[m.origin] + (m.parent_name ? ` from ${m.parent_name}` : "")],
  ["Architecture", (m) => m.architecture || "–"],
  ["Parameters", (m) => m.parameter_size || "–"],
  ["Quantization", (m) => m.quantization || "–"],
  ["Context length", (m) => number(m.context_length)],
  ["Size", (m) => bytes(m.size_bytes)],
  ["Settings version", (m) => (m.version ? `v${m.version}` : "–")],
  ["System prompt", (m) => m.current_version?.system_prompt || "–"],
];

const show = (value: unknown) => (value === undefined ? "default" : Array.isArray(value) ? value.join("  ") : String(value));

function Comparison({ a, b }: { a: number; b: number }) {
  const first = useModel(a);
  const second = useModel(b);
  const left = useRun(a);
  const right = useRun(b);
  const error = first.error ?? second.error;
  if (error) return <Alert type="error" showIcon title={error.message} />;
  if (!first.data || !second.data) return <Table loading columns={[]} dataSource={[]} />;

  const [x, y] = [first.data, second.data];
  const settings = [...new Set([x, y].flatMap((m) => Object.keys(m.current_version?.parameters ?? {})))].sort();
  const rows = [
    ...ROWS.map(([label, read]) => ({ label, a: read(x), b: read(y) })),
    ...settings.map((key) => ({
      label: key,
      a: show(x.current_version?.parameters[key]),
      b: show(y.current_version?.parameters[key]),
    })),
  ];
  const cell = (value: string, row: { a: string; b: string }) => (
    <span style={{ fontWeight: row.a === row.b ? undefined : 600, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{value}</span>
  );

  // One after the other: together they would compete for memory and distort the speeds.
  async function both(prompt: string) {
    await left.start(prompt);
    await right.start(prompt);
  }
  return (
    <>
      <Table
        size="small"
        rowKey="label"
        pagination={false}
        dataSource={rows}
        columns={[
          { title: "Differences are bold", dataIndex: "label", width: 180 },
          { title: x.name, dataIndex: "a", render: cell },
          { title: y.name, dataIndex: "b", render: cell },
        ]}
      />
      <PromptBox
        running={left.run.running || right.run.running}
        onRun={(prompt) => void both(prompt)}
        onStop={() => {
          left.stop();
          right.stop();
        }}
      />
      <div className="halves">
        <Card size="small" title={x.name}>
          <RunOutput run={left.run} />
        </Card>
        <Card size="small" title={y.name}>
          <RunOutput run={right.run} />
        </Card>
      </div>
    </>
  );
}
