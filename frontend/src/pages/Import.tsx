import { FolderOpenOutlined, InboxOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, App, Button, Card, Empty, Flex, Form, Progress, Radio, Segmented, Table, Tag, Typography, Upload } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { useAction, useJobs } from "../api/hooks";
import type { ModelJob, ServerFile } from "../api/types";
import { uploadFile } from "../api/upload";
import { LoadError, PageHeader } from "../components/common";
import { ago, bytes } from "../format";
import { NameField } from "./Model";

/** Files directly in the chosen folder. Subfolders usually hold other formats of the same weights. */
export function topLevel(files: File[]): File[] {
  return files.filter((file) => {
    const depth = file.webkitRelativePath ? file.webkitRelativePath.split("/").length : 2;
    return depth <= 2 && !file.name.startsWith(".") && file.size > 0;
  });
}

export function suggestName(file: File): string {
  const folder = file.webkitRelativePath.split("/")[0];
  const base = folder || file.name.replace(/\.(gguf|tar)$/i, "");
  return base.replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^[^A-Za-z0-9]+/, "").slice(0, 80);
}

export function ImportPage() {
  const [form] = Form.useForm();
  const { message } = App.useApp();
  const [source, setSource] = useState<"upload" | "server">("upload");
  const [files, setFiles] = useState<File[]>([]);
  const [serverPath, setServerPath] = useState<string>();
  const [sent, setSent] = useState<number | null>(null);
  const abort = useRef<AbortController>(null);
  const serverFiles = useQuery({
    queryKey: ["server-files"],
    queryFn: () => api.get<ServerFile[]>("/models/server-files/"),
    enabled: source === "server",
  });
  const start = useAction((body: unknown) => api.post<ModelJob>("/model-jobs/", body), {
    done: "Import started",
    refresh: ["jobs"],
    onSuccess: () => {
      setFiles([]);
      setServerPath(undefined);
      form.resetFields();
    },
  });
  const total = files.reduce((sum, file) => sum + file.size, 0);
  const uploading = sent !== null;

  useEffect(() => () => abort.current?.abort(), []);
  useEffect(() => {
    if (!uploading) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, [uploading]);

  function choose(chosen: File[]) {
    const usable = topLevel(chosen);
    if (!usable.length) return void message.error("That folder has no files at its top level.");
    setFiles(usable);
    if (!form.getFieldValue("name")) form.setFieldValue("name", suggestName(usable[0]!));
  }

  async function submit(values: { name: string; description?: string }) {
    const body = { name: values.name, description: values.description ?? "" };
    if (source === "server") return start.mutate({ ...body, server_path: serverPath });
    const controller = (abort.current = new AbortController());
    try {
      setSent(0);
      const uploads: string[] = [];
      let before = 0;
      for (const file of files) {
        uploads.push(await uploadFile(file, (done) => setSent(before + done), controller.signal));
        before += file.size;
      }
      start.mutate({ ...body, uploads });
    } catch (error) {
      if (controller.signal.aborted) message.info("Upload cancelled");
      else message.error((error as Error).message);
    } finally {
      setSent(null);
    }
  }

  return (
    <div className="stack">
      <PageHeader title="Import a model" />
      <div className="split">
        <Card size="small">
          <Form form={form} layout="vertical" onFinish={submit} disabled={uploading}>
            <Segmented
              value={source}
              onChange={setSource}
              disabled={uploading}
              style={{ marginBottom: 16 }}
              options={[
                { value: "upload", label: "From this computer" },
                { value: "server", label: "From the server's import folder" },
              ]}
            />
            {source === "upload" ? (
              <Flex vertical gap={12} style={{ marginBottom: 24 }}>
                <Upload.Dragger
                  multiple={false}
                  showUploadList={false}
                  accept=".gguf,.tar"
                  beforeUpload={(file) => {
                    choose([file]);
                    return false;
                  }}
                >
                  <p className="ant-upload-drag-icon">
                    <InboxOutlined />
                  </p>
                  <p>Drop a .gguf file or an exported model package (.tar)</p>
                </Upload.Dragger>
                <Upload
                  directory
                  showUploadList={false}
                  beforeUpload={(file, list) => {
                    if (file === list[0]) choose(list);
                    return false;
                  }}
                >
                  <Button icon={<FolderOpenOutlined />}>Choose a Hugging Face model or adapter folder</Button>
                </Upload>
                {files.length > 0 && (
                  <Typography.Text>
                    {files.length === 1 ? files[0]!.name : `${files.length} files`}, {bytes(total)}
                  </Typography.Text>
                )}
              </Flex>
            ) : (
              <div style={{ marginBottom: 24 }}>
                <LoadError error={serverFiles.error} retry={() => void serverFiles.refetch()} />
                {serverFiles.data?.length === 0 && (
                  <Empty description="The import folder is empty. Copy large files there instead of uploading them." />
                )}
                <Radio.Group value={serverPath} onChange={(event) => setServerPath(event.target.value as string)}>
                  <Flex vertical gap={8}>
                    {serverFiles.data?.map((item) => (
                      <Radio key={item.path} value={item.path}>
                        {item.path} <Typography.Text type="secondary">{bytes(item.size)}</Typography.Text>
                      </Radio>
                    ))}
                  </Flex>
                </Radio.Group>
              </div>
            )}
            <NameField />
            {uploading && (
              <div className="toolbar" style={{ marginBottom: 16 }}>
                <Progress percent={Math.floor((100 * sent) / total)} style={{ flex: 1 }} aria-label="Upload progress" />
                <Button disabled={false} onClick={() => abort.current?.abort()}>
                  Cancel
                </Button>
              </div>
            )}
            <Button
              type="primary"
              htmlType="submit"
              loading={uploading || start.isPending}
              disabled={uploading || (source === "upload" ? !files.length : !serverPath)}
            >
              {uploading ? `Uploading ${bytes(sent)} of ${bytes(total)}` : "Import"}
            </Button>
          </Form>
        </Card>
        <Card size="small" title="Which file do I need?">
          <Typography.Paragraph>
            <strong>To answer prompts:</strong> a GGUF file. It is added to Ollama.
          </Typography.Paragraph>
          <Typography.Paragraph>
            <strong>To fine-tune:</strong> the original Hugging Face folder with config.json, tokenizer files and .safetensors weights. It is stored
            for training and does not run in Ollama until it is converted.
          </Typography.Paragraph>
          <Alert type="info" showIcon title="Pickle weights (.bin, .pt) are refused because opening them can run hidden code." />
        </Card>
      </div>
      <Jobs />
    </div>
  );
}

const JOB_TAG = {
  queued: <Tag>Waiting</Tag>,
  running: <Tag color="processing">Running</Tag>,
  succeeded: <Tag color="success">Done</Tag>,
  failed: <Tag color="error">Failed</Tag>,
};

function Jobs() {
  const jobs = useJobs(true);
  const retry = useAction((id: number) => api.post(`/model-jobs/${id}/retry/`), { refresh: ["jobs"] });
  return (
    <Card size="small" title="Imports">
      <LoadError error={jobs.error} retry={() => void jobs.refetch()} />
      <Table
        size="small"
        rowKey="id"
        loading={jobs.isPending}
        dataSource={jobs.data}
        pagination={{ pageSize: 10, hideOnSinglePage: true }}
        scroll={{ x: true }}
        locale={{ emptyText: "No imports yet" }}
        columns={[
          { title: "Name", dataIndex: "name", render: (name, row) => (row.model ? <Link to={`/models/${row.model}`}>{name}</Link> : name) },
          { title: "Status", dataIndex: "status", render: (status: ModelJob["status"]) => JOB_TAG[status] },
          {
            title: "Progress",
            key: "progress",
            width: "45%",
            render: (_, row) =>
              row.status === "failed" ? (
                <Typography.Text type="danger">{row.error}</Typography.Text>
              ) : row.status === "running" ? (
                <>
                  <Progress percent={row.progress} size="small" aria-label={`Import of ${row.name}`} />
                  <Typography.Text type="secondary">{row.step}</Typography.Text>
                </>
              ) : (
                row.step
              ),
          },
          { title: "Started", dataIndex: "created_at", render: ago },
          {
            title: "",
            key: "action",
            render: (_, row) =>
              row.status === "failed" && (
                <Button size="small" onClick={() => retry.mutate(row.id)}>
                  Try again
                </Button>
              ),
          },
        ]}
      />
    </Card>
  );
}
