import { ImportOutlined, StarFilled, SyncOutlined } from "@ant-design/icons";
import { Badge, Button, Empty, Input, Segmented, Switch, Table, Tag, Tooltip, Typography } from "antd";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../api/client";
import { useAction, useCan, useModels } from "../api/hooks";
import type { Model, ModelKind } from "../api/types";
import { KIND_LABEL, LoadError, ORIGIN_LABEL, PageHeader, StatusTag } from "../components/common";
import { bytes, number } from "../format";

export function ModelsPage() {
  const can = useCan();
  const manage = can("models.manage");
  const navigate = useNavigate();
  const query = useModels();
  const [kind, setKind] = useState<ModelKind>("runtime");
  const [search, setSearch] = useState("");
  const [picked, setPicked] = useState<number[]>([]);
  const refresh = ["models", "dashboard"];
  const sync = useAction(() => api.post("/models/sync/"), { done: "Models are up to date with Ollama", refresh });
  const activate = useAction((model: Model) => api.post(`/models/${model.id}/active/`, { value: !model.is_active }), { refresh });

  const all = query.data ?? [];
  const rows = all.filter((m) => m.kind === kind && m.name.toLowerCase().includes(search.toLowerCase()));
  const count = (value: ModelKind) => all.filter((m) => m.kind === value).length;

  return (
    <div className="stack">
      <PageHeader
        title="Models"
        note={manage ? "Ollama models answer prompts. Training checkpoints are for fine-tuning." : "Models you can use"}
        actions={
          <>
            {picked.length === 2 && (
              <Button onClick={() => navigate(`/models/compare?a=${picked[0]}&b=${picked[1]}`)}>Compare selected</Button>
            )}
            {manage && (
              <>
                <Button icon={<SyncOutlined spin={sync.isPending} />} onClick={() => sync.mutate()} disabled={sync.isPending}>
                  Sync with Ollama
                </Button>
                <Button type="primary" icon={<ImportOutlined />} onClick={() => navigate("/models/import")}>
                  Import
                </Button>
              </>
            )}
          </>
        }
      />
      <LoadError error={query.error} retry={() => void query.refetch()} />
      <div className="toolbar spread">
        {manage ? (
          <Segmented
            value={kind}
            onChange={(value) => {
              setKind(value);
              setPicked([]);
            }}
            options={(["runtime", "checkpoint", "adapter"] as const).map((value) => ({
              value,
              label: `${KIND_LABEL[value]}s (${count(value)})`,
            }))}
          />
        ) : (
          <span />
        )}
        <Input.Search placeholder="Search by name" allowClear onChange={(e) => setSearch(e.target.value)} style={{ maxWidth: 260 }} />
      </div>
      <Table
        size="middle"
        rowKey="id"
        loading={query.isPending}
        dataSource={rows}
        scroll={{ x: "max-content" }}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        rowSelection={
          kind === "runtime"
            ? {
                selectedRowKeys: picked,
                hideSelectAll: true,
                onChange: (keys) => setPicked(keys as number[]),
                getCheckboxProps: (row) => ({
                  disabled: picked.length >= 2 && !picked.includes(row.id),
                  "aria-label": `Select ${row.name} to compare`,
                }),
              }
            : undefined
        }
        locale={{
          emptyText: (
            <Empty
              description={
                search
                  ? "No model matches"
                  : kind === "runtime"
                    ? "No models yet. Sync with Ollama, or import a GGUF file."
                    : "None yet. Import a Hugging Face folder with safetensors weights."
              }
            />
          ),
        }}
        columns={[
          {
            title: "Name",
            dataIndex: "name",
            sorter: (a, b) => a.name.localeCompare(b.name),
            render: (_, row) => (
              <div>
                <Link to={`/models/${row.id}`}>{row.name}</Link>{" "}
                {row.is_default && (
                  <Tag color="blue" icon={<StarFilled />}>
                    Default
                  </Tag>
                )}
                {row.is_training_base && <Tag color="blue">Training base</Tag>}
                {!row.is_present && (
                  <Tooltip title="Ollama no longer has this model">
                    <Tag color="error">Missing</Tag>
                  </Tooltip>
                )}
                <br />
                <Typography.Text type="secondary">
                  {ORIGIN_LABEL[row.origin]}
                  {row.parent_name && ` from ${row.parent_name}`}
                </Typography.Text>
              </div>
            ),
          },
          { title: "Architecture", dataIndex: "architecture", render: (v) => v || "–" },
          { title: "Parameters", dataIndex: "parameter_size", align: "right", render: (v) => v || "–" },
          { title: kind === "runtime" ? "Quantization" : "Precision", dataIndex: "quantization", render: (v) => v || "–" },
          { title: "Context", dataIndex: "context_length", align: "right", render: (v) => number(v) },
          { title: "Size", dataIndex: "size_bytes", align: "right", sorter: (a, b) => a.size_bytes - b.size_bytes, render: bytes },
          ...(manage
            ? [
                {
                  title: "Fine-tuning",
                  dataIndex: "training_status",
                  render: (value: Model["training_status"]) => <StatusTag status={value} />,
                },
              ]
            : []),
          ...(kind === "runtime"
            ? [
                {
                  title: "Active",
                  key: "active",
                  render: (_: unknown, row: Model) =>
                    manage ? (
                      <Switch
                        checked={row.is_active}
                        aria-label={`${row.name} active`}
                        loading={activate.isPending && activate.variables?.id === row.id}
                        disabled={!row.is_present || row.inference_status !== "ready" || row.is_default}
                        onChange={() => activate.mutate(row)}
                      />
                    ) : (
                      <Badge status="success" text="Active" />
                    ),
                },
              ]
            : []),
        ]}
      />
    </div>
  );
}
