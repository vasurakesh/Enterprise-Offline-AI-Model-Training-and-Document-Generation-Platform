import { FileAddOutlined, FolderOpenOutlined, InboxOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Form, Select, Skeleton, Table, Tag, Typography, Upload } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { ApiError, api } from "../api/client";
import { useCategories, useDocumentOptions, useMe } from "../api/hooks";
import type { DocumentDetail, DocumentOptions, Visibility } from "../api/types";
import { uploadFile } from "../api/upload";
import { LoadError, PageHeader } from "../components/common";
import { PlacementFields, placementValues, TagsInput } from "../components/documents";
import { bytes } from "../format";

const AT_ONCE = 3;

export interface Item {
  key: number;
  file: File;
  path: string;
  state: "waiting" | "sending" | "done" | "duplicate" | "failed";
  note?: string;
  document?: { id: number; title: string };
}

/** Leaves out files that computers create themselves, and explains refused ones before sending them. */
export function toItems(files: File[], options: Pick<DocumentOptions, "extensions" | "max_bytes">, firstKey: number): Item[] {
  return files
    .filter((file) => !/^(\.|~\$|thumbs\.db$|desktop\.ini$)/i.test(file.name))
    .map((file, index) => {
      const suffix = /\.[^.]+$/.exec(file.name)?.[0].toLowerCase() ?? "";
      const note = !options.extensions.includes(suffix)
        ? `Files of type ${suffix || "unknown"} are not supported`
        : file.size === 0
          ? "The file is empty"
          : file.size > options.max_bytes
            ? `Larger than the limit of ${bytes(options.max_bytes)}`
            : undefined;
      return { key: firstKey + index, file, path: file.webkitRelativePath || file.name, state: note ? "failed" : "waiting", note };
    });
}

interface Values {
  visibility: Visibility;
  department?: number;
  shared_departments?: number[];
  category?: number;
  tags?: string[];
  knowledge_bases?: number[];
}

export function DocumentUploadPage() {
  const [form] = Form.useForm<Values>();
  const [params] = useSearchParams();
  const { data: me } = useMe();
  const client = useQueryClient();
  const options = useDocumentOptions();
  const categories = useCategories();
  const [items, setItems] = useState<Item[]>([]);
  const [running, setRunning] = useState(false);
  const abort = useRef<AbortController>(null);
  const nextKey = useRef(0);

  useEffect(() => () => abort.current?.abort(), []);
  useEffect(() => {
    if (!running) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, [running]);

  if (!options.data) return options.error ? <LoadError error={options.error} retry={() => void options.refetch()} /> : <Skeleton active />;
  const { visibilities, own_departments, knowledge_bases, extensions, max_bytes } = options.data;

  function choose(files: File[]) {
    const added = toItems(files, options.data!, nextKey.current);
    nextKey.current += files.length;
    setItems((old) => [...old, ...added]);
  }
  const change = (key: number, patch: Partial<Item>) => setItems((old) => old.map((item) => (item.key === key ? { ...item, ...patch } : item)));

  async function send(item: Item, body: object, signal: AbortSignal) {
    change(item.key, { state: "sending", note: undefined });
    try {
      const upload = await uploadFile(item.file, () => undefined, signal, "/document-uploads/");
      const document = await api.post<DocumentDetail>("/documents/", {
        ...body,
        upload,
        source_path: item.file.webkitRelativePath,
        allow_duplicate: item.state === "duplicate",
      });
      change(item.key, { state: "done", document });
    } catch (error) {
      if (signal.aborted) change(item.key, { state: "waiting" });
      else if (error instanceof ApiError && error.status === 409) {
        const { duplicate } = error.body as { duplicate: { id: string; title: string } };
        change(item.key, { state: "duplicate", document: { id: Number(duplicate.id), title: duplicate.title } });
      } else change(item.key, { state: "failed", note: (error as Error).message });
    }
  }

  async function start(queue: Item[]) {
    const values = await form.validateFields().catch(() => null);
    if (!values) return;
    const body = {
      ...placementValues(values),
      category: values.category ?? null,
      tags: values.tags ?? [],
      knowledge_bases: values.knowledge_bases ?? [],
    };
    const controller = (abort.current = new AbortController());
    const waiting = [...queue];
    setRunning(true);
    const work = async () => {
      for (let item = waiting.shift(); item && !controller.signal.aborted; item = waiting.shift()) await send(item, body, controller.signal);
    };
    await Promise.all(Array.from({ length: AT_ONCE }, work));
    setRunning(false);
    for (const key of ["documents", "knowledge-bases", "dashboard"]) void client.invalidateQueries({ queryKey: [key] });
  }

  const waiting = items.filter((item) => item.state === "waiting");
  const finished = items.filter((item) => item.state === "done").length;
  const base = Number(params.get("knowledge_base"));
  const department = me?.department && own_departments.includes(me.department) ? me.department : undefined;
  const picker = (label: string, icon: React.ReactNode, directory: boolean) => (
    <Upload
      multiple
      directory={directory}
      accept={directory ? undefined : extensions.join(",")}
      showUploadList={false}
      disabled={running}
      beforeUpload={(file, list) => {
        if (file === list[0]) choose(list);
        return false;
      }}
    >
      <Button icon={icon} disabled={running}>
        {label}
      </Button>
    </Upload>
  );

  return (
    <div className="stack">
      <PageHeader title="Upload documents" note="PDF, Word, Excel, PowerPoint, OpenDocument, text, web pages, data files and scans" />
      <div className="split">
        <Card size="small">
          <div className="stack">
            <Upload.Dragger
              directory
              multiple
              openFileDialogOnClick={false}
              showUploadList={false}
              disabled={running}
              beforeUpload={(file, list) => {
                if (file === list[0]) choose(list);
                return false;
              }}
            >
              <p className="ant-upload-drag-icon">
                <InboxOutlined />
              </p>
              <p>Drop files or folders here</p>
              <Typography.Text type="secondary">Up to {bytes(max_bytes)} each</Typography.Text>
            </Upload.Dragger>
            <div className="toolbar">
              {picker("Choose files", <FileAddOutlined />, false)}
              {picker("Choose a folder", <FolderOpenOutlined />, true)}
            </div>
            {items.length > 0 && (
              <>
                <div className="toolbar spread">
                  <span aria-live="polite">
                    {finished} of {items.length} uploaded
                  </span>
                  <span className="toolbar">
                    {running ? (
                      <Button onClick={() => abort.current?.abort()}>Stop</Button>
                    ) : (
                      <Button type="text" onClick={() => setItems([])}>
                        Clear list
                      </Button>
                    )}
                    <Button type="primary" loading={running} disabled={!waiting.length} onClick={() => void start(waiting)}>
                      {running ? "Uploading" : waiting.length ? `Upload ${waiting.length} ${waiting.length === 1 ? "file" : "files"}` : "Upload"}
                    </Button>
                  </span>
                </div>
                <Table
                  size="small"
                  rowKey="key"
                  dataSource={items}
                  pagination={{ pageSize: 20, hideOnSinglePage: true, showSizeChanger: false }}
                  scroll={{ x: true }}
                  columns={[
                    { title: "File", dataIndex: "path", render: (path: string) => <span style={{ overflowWrap: "anywhere" }}>{path}</span> },
                    { title: "Size", key: "size", align: "right", render: (_, item) => bytes(item.file.size) },
                    { title: "Result", key: "result", render: (_, item) => <Result item={item} again={running ? undefined : () => void start([item])} /> },
                  ]}
                />
                {finished > 0 && !running && (
                  <Alert
                    type="success"
                    showIcon
                    title={
                      <>
                        The text is now being read in the background. <Link to="/documents">See progress in Documents</Link>
                      </>
                    }
                  />
                )}
              </>
            )}
          </div>
        </Card>
        <Card size="small" title="For all files in this upload">
          <Form
            form={form}
            layout="vertical"
            disabled={running}
            initialValues={{
              visibility: department && visibilities.includes("department") ? "department" : "private",
              department,
              knowledge_bases: knowledge_bases.some((item) => item.id === base) ? [base] : [],
            }}
          >
            <PlacementFields />
            <Form.Item name="category" label="Category" extra="Leave empty to let the platform suggest one for each document">
              <Select
                allowClear
                showSearch={{ optionFilterProp: "label" }}
                placeholder="Suggest automatically"
                options={categories.data?.map((item) => ({ value: item.id, label: item.name }))}
              />
            </Form.Item>
            <Form.Item name="tags" label="Tags">
              <TagsInput />
            </Form.Item>
            {knowledge_bases.length > 0 && (
              <Form.Item name="knowledge_bases" label="Knowledge bases">
                <Select mode="multiple" optionFilterProp="label" placeholder="None" options={knowledge_bases.map((item) => ({ value: item.id, label: item.name }))} />
              </Form.Item>
            )}
          </Form>
        </Card>
      </div>
    </div>
  );
}

function Result({ item, again }: { item: Item; again?: () => void }) {
  if (item.state === "waiting") return <Tag>Waiting</Tag>;
  if (item.state === "sending") return <Tag color="processing">Uploading</Tag>;
  if (item.state === "done") return <Link to={`/documents/${item.document!.id}`}>Uploaded</Link>;
  if (item.state === "duplicate")
    return (
      <>
        Already here as <Link to={`/documents/${item.document!.id}`}>{item.document!.title}</Link>{" "}
        {again && (
          <Button size="small" onClick={again}>
            Upload anyway
          </Button>
        )}
      </>
    );
  return <Typography.Text type="danger">{item.note}</Typography.Text>;
}
