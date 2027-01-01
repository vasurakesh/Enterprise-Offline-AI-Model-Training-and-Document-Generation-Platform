import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Button, Card, Empty, Flex, Progress, Segmented, Select, Skeleton, Statistic, Table, Tag, Typography } from "antd";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { useCan, useMe, useModels } from "../api/hooks";
import type { Dashboard, DocumentStats, SystemData, SystemSample } from "../api/types";
import { RequestsChart, UsageChart } from "../components/charts";
import { LoadError, PageHeader } from "../components/common";
import { actionText, ago, bytes, number } from "../format";

export function DashboardPage() {
  const [range, setRange] = useState("7d");
  const [model, setModel] = useState<number>();
  const { data: me } = useMe();
  const can = useCan();
  const admin = can("system.view");
  const models = useModels();
  const query = useQuery({
    queryKey: ["dashboard", range, model],
    queryFn: () => api.get<Dashboard>(`/dashboard/?range=${range}${model ? `&model=${model}` : ""}`),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
  });
  const data = query.data;

  return (
    <div className="stack">
      <PageHeader title={`Welcome, ${me?.first_name || me?.username}`} />
      <LoadError error={query.error} retry={() => void query.refetch()} />
      {query.isPending && <Skeleton active />}
      {data && (
        <>
          <div className="tiles">
            <Card size="small">
              <Typography.Text type="secondary">Default model</Typography.Text>
              {data.default_model ? (
                <div style={{ fontSize: 18, overflowWrap: "anywhere" }}>
                  <Link to={`/models/${data.default_model.id}`}>{data.default_model.name}</Link>{" "}
                  <Tag>v{data.default_model.version}</Tag>
                </div>
              ) : (
                <div style={{ fontSize: 18 }}>{can("models.manage") ? <Link to="/models">Choose one</Link> : "Not set"}</div>
              )}
            </Card>
            {data.models && (
              <>
                <Tile title="Installed in Ollama" value={data.models.installed} note={`${data.models.active} active`} />
                <Tile title="Training checkpoints" value={data.models.checkpoints} note={`${data.models.adapters} adapters`} />
                <Tile title="Fine-tuned models" value={data.models.fine_tuned} note="Training starts in phase 5" />
                {data.search_index && (
                  <Tile
                    title="Vector database"
                    value={data.search_index.vectors}
                    note={
                      data.search_index.vectors === null
                        ? "Does not answer"
                        : [`passages of ${number(data.search_index.indexed)} documents`, data.search_index.waiting && `${number(data.search_index.waiting)} waiting`, data.search_index.failed && `${number(data.search_index.failed)} failed`].filter(Boolean).join(", ")
                    }
                  />
                )}
              </>
            )}
          </div>

          {data.documents && <Documents stats={data.documents} />}

          {admin && <Hardware />}

          {data.inference && data.imports && (
            <>
              <div className="toolbar">
                <Segmented
                  value={range}
                  onChange={setRange}
                  options={[
                    { value: "24h", label: "24 hours" },
                    { value: "7d", label: "7 days" },
                    { value: "30d", label: "30 days" },
                  ]}
                />
                <Select
                  allowClear
                  placeholder="All models"
                  aria-label="Filter by model"
                  style={{ minWidth: 220 }}
                  value={model}
                  onChange={setModel}
                  options={models.data?.filter((m) => m.kind === "runtime").map((m) => ({ value: m.id, label: m.name }))}
                />
              </div>
              <div className="stack" style={{ opacity: query.isPlaceholderData ? 0.6 : 1 }}>
                <div className="tiles">
                  <Tile
                    title="Prompts run"
                    value={data.inference.totals.requests}
                    note={`${data.inference.totals.failed} failed`}
                  />
                  <Tile title="Tokens generated" value={data.inference.totals.output_tokens} />
                  <Tile title="Average speed" value={data.inference.totals.tokens_per_second} digits={1} unit="tokens/s" />
                  <Tile title="Models imported" value={data.imports.succeeded} note={`${data.imports.failed} failed (all models)`} />
                </div>
                <div className="halves">
                  <Card title="Prompts run" size="small">
                    <RequestsChart data={data.inference.series} hourly={range === "24h"} />
                  </Card>
                  <Card title="Performance by model" size="small">
                    <Table
                      size="small"
                      rowKey="model_id"
                      pagination={false}
                      scroll={{ x: true }}
                      dataSource={data.inference.by_model}
                      locale={{ emptyText: "No prompts in this period" }}
                      columns={[
                        { title: "Model", dataIndex: "model__name" },
                        { title: "Prompts", dataIndex: "requests", align: "right" },
                        { title: "Tokens/s", dataIndex: "tokens_per_second", align: "right", render: (v) => number(v, 1) },
                        {
                          title: "First token",
                          dataIndex: "first_token_ms",
                          align: "right",
                          render: (v) => (v == null ? "–" : `${number(v / 1000, 2)} s`),
                        },
                      ]}
                    />
                  </Card>
                </div>
              </div>
            </>
          )}

          <div className="halves">
            <Card title={can("audit.view") ? "Recent activity" : "Your recent activity"} size="small">
              {data.activity.length === 0 && <Empty description="Nothing yet" />}
              <Flex vertical gap={8}>
                {data.activity.map((item) => (
                  <div key={item.id} className="toolbar spread" style={{ flexWrap: "nowrap" }}>
                    <span style={{ overflowWrap: "anywhere" }}>
                      <strong>{item.actor ?? "Someone"}</strong> {actionText(item.action)} {item.target}
                    </span>
                    <Typography.Text type="secondary" style={{ whiteSpace: "nowrap" }}>
                      {ago(item.time)}
                    </Typography.Text>
                  </div>
                ))}
              </Flex>
            </Card>
            <Card title="Not available yet" size="small">
              <Flex vertical gap={8}>
                {data.planned.map((item) => (
                  <div key={item.key} className="toolbar spread">
                    {item.label} <Tag>Phase {item.phase}</Tag>
                  </div>
                ))}
              </Flex>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}

function Documents({ stats }: { stats: DocumentStats }) {
  const most = Math.max(1, ...stats.by_category.map((row) => row.count));
  const notes = [stats.processing && `${number(stats.processing)} in progress`, stats.failed && `${number(stats.failed)} failed`].filter(Boolean);
  return (
    <Card size="small" title="Documents you can open" extra={<Link to="/documents">All documents</Link>}>
      {stats.total === 0 ? (
        <Empty description="No documents yet">
          <Link to="/documents/upload">Upload the first ones</Link>
        </Empty>
      ) : (
        <div className="split">
          <div className="tiles" style={{ alignContent: "start" }}>
            <Statistic title="Uploaded" value={number(stats.total)} />
            <div>
              <Statistic title="Processed" value={number(stats.processed)} />
              <Typography.Text type="secondary">{notes.join(", ")}</Typography.Text>
            </div>
            <Statistic title="Searchable" value={number(stats.searchable)} />
            <Statistic title="Knowledge bases" value={number(stats.knowledge_bases)} />
            <Statistic title="Words read" value={number(stats.words)} />
            <Statistic title="File size" value={bytes(stats.storage_bytes)} />
          </div>
          <Flex vertical gap={4}>
            <Typography.Text type="secondary">By category</Typography.Text>
            {stats.by_category.map((row) => (
              <Link key={row.id ?? "none"} to={`/documents?category=${row.id ?? "none"}`} className="toolbar spread" style={{ color: "inherit", flexWrap: "nowrap" }}>
                <span style={{ flex: 1 }}>{row.name ?? "Not categorized"}</span>
                <Progress percent={(100 * row.count) / most} showInfo={false} status="normal" size="small" style={{ flex: 1, margin: 0 }} aria-hidden />
                <span style={{ minWidth: 32, textAlign: "end" }}>{number(row.count)}</span>
              </Link>
            ))}
          </Flex>
        </div>
      )}
    </Card>
  );
}

function Tile(props: { title: string; value: number | null; note?: string; unit?: string; digits?: number }) {
  return (
    <Card size="small">
      <Statistic title={props.title} value={number(props.value, props.digits)} suffix={props.value == null ? undefined : props.unit} />
      {props.note && <Typography.Text type="secondary">{props.note}</Typography.Text>}
    </Card>
  );
}

function Hardware() {
  const [range, setRange] = useState("1h");
  const query = useQuery({
    queryKey: ["system", range],
    queryFn: () => api.get<SystemData>(`/system/?range=${range}`),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
  });
  const latest = query.data?.latest;
  return (
    <Card
      size="small"
      title="Hardware"
      extra={
        <Segmented
          size="small"
          value={range}
          onChange={setRange}
          options={[
            { value: "1h", label: "1 hour" },
            { value: "24h", label: "24 hours" },
            { value: "7d", label: "7 days" },
          ]}
        />
      }
    >
      <LoadError error={query.error} retry={() => void query.refetch()} />
      {query.data && !latest && (
        <Empty description="No readings yet. The first one arrives within seconds of the worker starting.">
          <Link to="/health">
            <Button>Check system health</Button>
          </Link>
        </Empty>
      )}
      {latest && (
        <div className="split">
          <UsageChart data={query.data!.history} withGpu={latest.gpu_percent !== null} long={range !== "1h"} />
          <Meters sample={latest} />
        </div>
      )}
    </Card>
  );
}

function Meters({ sample }: { sample: SystemSample }) {
  const share = (used: number, total: number) => (total ? (100 * used) / total : 0);
  const rows = [
    { label: "CPU", percent: sample.cpu_percent, detail: "" },
    { label: "Memory", percent: share(sample.ram_used, sample.ram_total), detail: `${bytes(sample.ram_used)} of ${bytes(sample.ram_total)}` },
    { label: "Disk", percent: share(sample.disk_used, sample.disk_total), detail: `${bytes(sample.disk_used)} of ${bytes(sample.disk_total)}` },
  ];
  if (sample.gpu_percent !== null) rows.push({ label: "GPU", percent: sample.gpu_percent, detail: sample.gpus.map((gpu) => gpu.name).join(", ") });
  if (sample.gpu_memory_total)
    rows.push({
      label: "GPU memory",
      percent: share(sample.gpu_memory_used ?? 0, sample.gpu_memory_total),
      detail: `${bytes(sample.gpu_memory_used)} of ${bytes(sample.gpu_memory_total)}`,
    });
  return (
    <Flex vertical gap={12}>
      {rows.map((row) => (
        <div key={row.label}>
          <div className="toolbar spread">
            <span>{row.label}</span>
            <Typography.Text type="secondary">{row.detail}</Typography.Text>
          </div>
          <Progress
            percent={Math.round(row.percent)}
            size="small"
            status={row.percent >= 95 ? "exception" : "normal"}
            format={(value) => `${value}%`}
            aria-label={`${row.label} usage`}
          />
        </div>
      ))}
      {sample.gpus.length === 0 && (
        <Typography.Text type="secondary">No NVIDIA GPU is visible to the worker. Models run on the CPU, or on a GPU only Ollama can see.</Typography.Text>
      )}
    </Flex>
  );
}
