import { StarFilled } from "@ant-design/icons";
import { Alert, App, Button, Card, Descriptions, Dropdown, Flex, Form, Input, Modal, Popconfirm, Result, Skeleton, Table, Tabs, Tag, Typography } from "antd";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ApiError, api } from "../api/client";
import { useAction, useCan, useModel } from "../api/hooks";
import type { ModelDetail, ModelVersion, Verdict } from "../api/types";
import { KIND_LABEL, LoadError, ORIGIN_LABEL, PageHeader, StatusTag } from "../components/common";
import { cleanParameters, ParameterForm } from "../components/ParameterForm";
import { PromptRunner } from "../components/PromptRunner";
import { bytes, dateTime, number } from "../format";

const REFRESH = ["models", "dashboard"];

export function ModelPage() {
  const { id = "" } = useParams();
  const query = useModel(/^\d+$/.test(id) ? Number(id) : -1);
  if (query.error instanceof ApiError && query.error.status === 404)
    return <Result status="404" title="This model is not available" extra={<Link to="/models">Back to models</Link>} />;
  if (query.error) return <LoadError error={query.error} retry={() => void query.refetch()} />;
  if (!query.data) return <Skeleton active />;
  return <ModelView key={id} model={query.data} />;
}

function ModelView({ model }: { model: ModelDetail }) {
  const can = useCan();
  const manage = can("models.manage");
  const runtime = model.kind === "runtime";
  const runnable = runtime && model.is_present && model.compatibility.inference.status === "ready";
  const [dialog, setDialog] = useState<"clone" | "customize" | "delete" | null>(null);
  const path = `/models/${model.id}`;
  const setActive = useAction((value: boolean) => api.post(`${path}/active/`, { value }), { refresh: REFRESH });
  const setDefault = useAction(() => api.post(`${path}/default/`), { done: "This is now the default model", refresh: REFRESH });
  const setBase = useAction((value: boolean) => api.post(`${path}/training-base/`, { value }), { refresh: REFRESH });

  const more = [
    ...(manage && runtime && model.is_present
      ? [
          { key: "clone", label: "Clone", onClick: () => setDialog("clone") },
          { key: "customize", label: "Build a custom model", onClick: () => setDialog("customize") },
        ]
      : []),
    ...(can("models.export")
      ? [
          {
            key: "export",
            label: "Export with weights",
            disabled: !model.weights_exportable,
            onClick: () => location.assign(`/api/v1${path}/export/`),
          },
          {
            key: "config",
            label: "Export configuration only",
            onClick: () => location.assign(`/api/v1${path}/export/?weights=false`),
          },
        ]
      : []),
    ...(can("models.delete")
      ? [{ key: "delete", label: "Delete", danger: true, disabled: model.is_default, onClick: () => setDialog("delete") }]
      : []),
  ];

  return (
    <div className="stack">
      <PageHeader
        title={
          <span className="toolbar" style={{ overflowWrap: "anywhere" }}>
            {model.name}
            {model.is_default && (
              <Tag color="blue" icon={<StarFilled />}>
                Default
              </Tag>
            )}
            {runtime && model.is_present && <Tag color={model.is_active ? "success" : "default"}>{model.is_active ? "Active" : "Inactive"}</Tag>}
            {model.is_training_base && <Tag color="blue">Training base</Tag>}
          </span>
        }
        note={model.description}
        actions={
          <>
            {manage && runnable && !model.is_default && (
              <Button loading={setActive.isPending} onClick={() => setActive.mutate(!model.is_active)}>
                {model.is_active ? "Deactivate" : "Activate for users"}
              </Button>
            )}
            {manage && model.is_active && !model.is_default && (
              <Button loading={setDefault.isPending} onClick={() => setDefault.mutate()}>
                Make default
              </Button>
            )}
            {manage && model.kind === "checkpoint" && model.compatibility.training.status === "ready" && (
              <Button loading={setBase.isPending} onClick={() => setBase.mutate(!model.is_training_base)}>
                {model.is_training_base ? "Remove as training base" : "Use as training base"}
              </Button>
            )}
            {more.length > 0 && (
              <Dropdown menu={{ items: more }} trigger={["click"]}>
                <Button>More actions</Button>
              </Dropdown>
            )}
          </>
        }
      />
      {!model.is_present && <Alert type="warning" showIcon title="Ollama no longer has this model. It was probably removed outside the platform." />}
      <Tabs
        items={[
          { key: "overview", label: "Overview", children: <Overview model={model} manage={manage} /> },
          ...(runnable && can("models.use") ? [{ key: "try", label: "Try it", children: <PromptRunner modelId={model.id} /> }] : []),
          ...(runtime && manage
            ? [
                { key: "settings", label: "Settings", children: <Settings key={model.current_version?.id} model={model} /> },
                { key: "history", label: "Settings history", children: <History model={model} /> },
              ]
            : []),
        ]}
      />
      {(dialog === "clone" || dialog === "customize") && <CopyDialog model={model} mode={dialog} onClose={() => setDialog(null)} />}
      {dialog === "delete" && <DeleteDialog model={model} onClose={() => setDialog(null)} />}
    </div>
  );
}

function VerdictView({ title, verdict }: { title: string; verdict: Verdict }) {
  return (
    <div>
      <div className="toolbar">
        <Typography.Text strong>{title}</Typography.Text>
        <StatusTag status={verdict.status} />
      </div>
      <Typography.Paragraph style={{ margin: "4px 0 0" }}>{verdict.summary}</Typography.Paragraph>
      {verdict.steps.length > 0 && (
        <ul style={{ margin: "4px 0 0", paddingInlineStart: 20 }}>
          {verdict.steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Overview({ model, manage }: { model: ModelDetail; manage: boolean }) {
  const { details } = model;
  const facts: [string, React.ReactNode][] = [
    ["Type", KIND_LABEL[model.kind]],
    ["Origin", ORIGIN_LABEL[model.origin]],
    ["Architecture", model.architecture || "–"],
    ["Parameters", model.parameter_size || "–"],
    [model.kind === "runtime" ? "Quantization" : "Precision", model.quantization || "–"],
    ["Context length", model.context_length ? `${number(model.context_length)} tokens` : "–"],
    ["Size", bytes(model.size_bytes)],
    ["Capabilities", details.capabilities?.join(", ") || "–"],
    ["Added", `${dateTime(model.created_at)}${model.created_by ? ` by ${model.created_by}` : ""}`],
  ];
  if (model.parent) facts.push(["Based on", <Link to={`/models/${model.parent}`}>{model.parent_name}</Link>]);
  if (details.checkpoint?.base_model) facts.push(["Base model", details.checkpoint.base_model]);
  if (model.derived.length)
    facts.push([
      "Built from this",
      <Flex wrap gap={8}>
        {model.derived.map((item) => (
          <Link key={item.id} to={`/models/${item.id}`}>
            {item.name}
          </Link>
        ))}
      </Flex>,
    ]);
  return (
    <div className="halves">
      <Card size="small" title="Details">
        <Descriptions column={1} size="small" items={facts.map(([label, children]) => ({ key: label, label, children }))} />
      </Card>
      {manage && (
        <Card size="small" title="What this model can do">
          <Flex vertical gap={20}>
            <VerdictView title="Answer prompts" verdict={model.compatibility.inference} />
            <VerdictView title="Be fine-tuned" verdict={model.compatibility.training} />
            {model.matching_checkpoints.length > 0 && (
              <div>
                <Typography.Text strong>Imported checkpoints with the same architecture</Typography.Text>
                <br />
                {model.matching_checkpoints.map((item) => (
                  <div key={item.id}>
                    <Link to={`/models/${item.id}`}>{item.name}</Link> ({item.parameter_size})
                  </div>
                ))}
                <Typography.Text type="secondary">Check that it is the same base model before you train.</Typography.Text>
              </div>
            )}
            {model.kind === "runtime" && !model.weights_exportable && (
              <Typography.Text type="secondary">
                Export with weights is off because Ollama's model folder is not mounted. See OLLAMA_MODELS_PATH in the deployment guide.
              </Typography.Text>
            )}
          </Flex>
        </Card>
      )}
      {details.files && (
        <Card size="small" title="Files" style={{ gridColumn: "1 / -1" }}>
          <Table
            size="small"
            rowKey="name"
            scroll={{ x: true }}
            pagination={{ pageSize: 10, hideOnSinglePage: true }}
            dataSource={details.files}
            columns={[
              { title: "Name", dataIndex: "name" },
              { title: "Size", dataIndex: "size", align: "right", render: bytes },
              { title: "SHA-256", dataIndex: "sha256", render: (v: string) => <Typography.Text code>{v.slice(0, 16)}…</Typography.Text> },
            ]}
          />
        </Card>
      )}
    </div>
  );
}

function Settings({ model }: { model: ModelDetail }) {
  const current = model.current_version;
  const save = useAction(
    (values: { system_prompt?: string; parameters?: Record<string, unknown>; note?: string }) =>
      api.post(`/models/${model.id}/versions/`, {
        system_prompt: values.system_prompt ?? "",
        parameters: cleanParameters(values.parameters),
        note: values.note ?? "",
      }),
    { done: "Saved as a new version", refresh: REFRESH },
  );
  return (
    <Card size="small">
      <Typography.Paragraph type="secondary">
        These settings apply when the platform runs this model. Each save creates a new version, and you can restore an old one. To make a model
        that keeps its settings in Ollama itself, use “Build a custom model”.
      </Typography.Paragraph>
      <Form
        layout="vertical"
        onFinish={save.mutate}
        initialValues={{ system_prompt: current?.system_prompt, parameters: current?.parameters }}
      >
        <ParameterForm contextLimit={model.context_length} />
        <Form.Item name="note" label="Note" extra="What changed, for the history">
          <Input maxLength={300} />
        </Form.Item>
        <Button type="primary" htmlType="submit" loading={save.isPending}>
          Save as version {(current?.number ?? 0) + 1}
        </Button>
      </Form>
    </Card>
  );
}

function History({ model }: { model: ModelDetail }) {
  const versions = useQuery({
    queryKey: ["models", model.id, "versions"],
    queryFn: () => api.get<ModelVersion[]>(`/models/${model.id}/versions/`),
  });
  const restore = useAction((number: number) => api.post(`/models/${model.id}/versions/${number}/restore/`), {
    done: "Restored as a new version",
    refresh: REFRESH,
  });
  return (
    <>
      <LoadError error={versions.error} retry={() => void versions.refetch()} />
      <Table
        rowKey="id"
        loading={versions.isPending}
        dataSource={versions.data}
        pagination={{ pageSize: 10, hideOnSinglePage: true }}
        scroll={{ x: true }}
        expandable={{
          expandedRowRender: (row) => (
            <Typography.Paragraph style={{ whiteSpace: "pre-wrap", margin: 0 }}>
              {row.system_prompt || "No system prompt"}
              {"\n\n"}
              {Object.entries(row.parameters)
                .map(([key, value]) => `${key} = ${JSON.stringify(value)}`)
                .join("\n") || "Default parameters"}
            </Typography.Paragraph>
          ),
        }}
        columns={[
          { title: "Version", dataIndex: "number", render: (v) => `v${v}` },
          { title: "Note", dataIndex: "note", render: (v) => v || "–" },
          { title: "By", dataIndex: "created_by", render: (v) => v ?? "System" },
          { title: "Saved", dataIndex: "created_at", render: dateTime },
          {
            title: "",
            key: "action",
            render: (_, row) =>
              row.number === model.current_version?.number ? (
                <Tag color="success">In use</Tag>
              ) : (
                <Popconfirm title={`Use the settings of version ${row.number} again?`} onConfirm={() => restore.mutate(row.number)}>
                  <Button size="small">Restore</Button>
                </Popconfirm>
              ),
          },
        ]}
      />
    </>
  );
}

function CopyDialog({ model, mode, onClose }: { model: ModelDetail; mode: "clone" | "customize"; onClose: () => void }) {
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);
  const navigate = useNavigate();
  const { message } = App.useApp();
  const custom = mode === "customize";
  const create = useAction(
    (body: unknown) => api.post<ModelDetail>(`/models/${model.id}/${mode}/`, body),
    {
      refresh: REFRESH,
      onSuccess: (created) => {
        message.success(`Created ${created.name}`);
        onClose();
        navigate(`/models/${created.id}`);
      },
    },
  );
  async function submit(values: { name: string; description?: string; system_prompt?: string; parameters?: Record<string, unknown> }) {
    setSaving(true);
    try {
      await create.mutateAsync({
        name: values.name,
        description: values.description ?? "",
        ...(custom && { system_prompt: values.system_prompt ?? "", parameters: cleanParameters(values.parameters) }),
      });
    } catch {
      // useAction has shown the error; keep the dialog open.
    } finally {
      setSaving(false);
    }
  }
  return (
    <Modal
      open
      width={custom ? 760 : 520}
      title={custom ? `Build a custom model from ${model.name}` : `Clone ${model.name}`}
      okText={custom ? "Build model" : "Clone"}
      confirmLoading={saving}
      onOk={form.submit}
      onCancel={onClose}
    >
      <Form
        form={form}
        name="copy" // prefixes the field ids, which would otherwise repeat those of the Settings tab
        layout="vertical"
        onFinish={submit}
        initialValues={{ system_prompt: model.current_version?.system_prompt, parameters: model.current_version?.parameters }}
      >
        <NameField />
        {custom && <ParameterForm contextLimit={model.context_length} />}
      </Form>
    </Modal>
  );
}

export function NameField() {
  return (
    <>
      <Form.Item
        name="name"
        label="Name"
        extra="For example letters:v1. Without a tag, Ollama adds :latest"
        rules={[
          { required: true, message: "Enter a name" },
          {
            pattern: /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}(:[A-Za-z0-9][A-Za-z0-9._-]{0,79})?$/,
            message: "Use letters, digits, dots, dashes and underscores, with an optional :tag",
          },
        ]}
      >
        <Input autoComplete="off" />
      </Form.Item>
      <Form.Item name="description" label="Description">
        <Input.TextArea maxLength={2000} autoSize={{ minRows: 1, maxRows: 4 }} />
      </Form.Item>
    </>
  );
}

function DeleteDialog({ model, onClose }: { model: ModelDetail; onClose: () => void }) {
  const [typed, setTyped] = useState("");
  const client = useQueryClient();
  const navigate = useNavigate();
  const remove = useAction(() => api.post(`/models/${model.id}/delete/`, { confirm_name: typed }), {
    done: `Deleted ${model.name}`,
    onSuccess: () => {
      // Only the list: this model's own page would answer 404 now.
      void client.invalidateQueries({ queryKey: ["models"], exact: true });
      navigate("/models");
    },
    refresh: ["dashboard"],
  });
  return (
    <Modal
      open
      title={`Delete ${model.name}?`}
      okText="Delete model"
      okButtonProps={{ danger: true, disabled: typed !== model.name }}
      confirmLoading={remove.isPending}
      onOk={() => remove.mutate()}
      onCancel={onClose}
    >
      <Typography.Paragraph>
        {model.kind === "runtime"
          ? "This removes the model from Ollama for everyone, including programs outside this platform."
          : "This deletes the imported files from the platform."}{" "}
        It can't be undone. Export the model first if you may need it again.
      </Typography.Paragraph>
      <Typography.Paragraph>
        Type <Typography.Text code>{model.name}</Typography.Text> to confirm.
      </Typography.Paragraph>
      <Input value={typed} onChange={(event) => setTyped(event.target.value)} aria-label="Model name" autoComplete="off" />
    </Modal>
  );
}
