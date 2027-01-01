import { DownloadOutlined, EditOutlined, LeftOutlined, MessageOutlined, RightOutlined, UploadOutlined } from "@ant-design/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, App, Button, Card, Descriptions, Dropdown, Empty, Flex, Form, Input, InputNumber, Modal, Pagination, Result, Select, Skeleton, Table, Tabs, Tag, Tooltip, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { ApiError, api } from "../api/client";
import { useAction, useCan, useCategories, useDocument, useDocumentOptions } from "../api/hooks";
import type { Block, DocumentDetail, DocumentVersion, KnowledgeBase, OutlineItem, Page } from "../api/types";
import { uploadFile } from "../api/upload";
import { LoadError, PageHeader } from "../components/common";
import { DocumentStatusTag, PlacementFields, SearchBox, TagsInput, VISIBILITY, pageText, placementValues } from "../components/documents";
import { DocumentConnections } from "../components/connections";
import { bytes, dateTime, number } from "../format";

const BLOCKS_PER_PAGE = 100;
const REFRESH = ["document", "documents", "document-versions", "knowledge-bases"];

export function DocumentPage() {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const { modal } = App.useApp();
  const query = useDocument(id);
  const versions = useQuery({
    queryKey: ["document-versions", id],
    queryFn: () => api.get<DocumentVersion[]>(`/documents/${id}/versions/`),
  });
  const can = useCan();
  // A link from an answer or a search result names the version and the place in it.
  const [params] = useSearchParams();
  const place = params.has("position") ? Number(params.get("position")) : undefined;
  const [chosen, setChosen] = useState<number | undefined>(Number(params.get("version")) || undefined);
  const [editing, setEditing] = useState(false);
  const [adding, setAdding] = useState(false);
  const reprocess = useAction((force_ocr: boolean) => api.post(`/documents/${id}/reprocess/`, { force_ocr }), {
    done: "Processing has started",
    refresh: REFRESH,
  });
  const remove = useAction(() => api.delete(`/documents/${id}/`), {
    done: "Document deleted",
    refresh: ["documents", "knowledge-bases", "dashboard"],
    onSuccess: () => navigate("/documents"),
  });

  if (query.error instanceof ApiError && query.error.status === 404)
    return <Result status="404" title="This document does not exist, or you don't have access to it" extra={<Link to="/documents">All documents</Link>} />;
  if (query.error) return <LoadError error={query.error} retry={() => void query.refetch()} />;
  if (!query.data || !versions.data) return versions.error ? <LoadError error={versions.error} retry={() => void versions.refetch()} /> : <Skeleton active />;

  const document = query.data;
  const latest = document.latest!;
  const shown = versions.data.find((item) => item.number === (chosen ?? document.current ?? latest.number)) ?? versions.data[0]!;
  const busy = latest.status === "queued" || latest.status === "processing";
  const hasText = shown.processed_at !== null;

  return (
    <div className="stack">
      <PageHeader
        title={document.title}
        note={[shown.format_label, pageText(shown), bytes(shown.size_bytes)].filter(Boolean).join(" · ")}
        actions={
          <>
            {can("models.use") && document.search_index?.status === "ready" && (
              <Button icon={<MessageOutlined />} onClick={() => navigate(`/chat?document=${id}`)}>
                Ask about it
              </Button>
            )}
            <Button icon={<DownloadOutlined />} href={`/api/v1/documents/${id}/versions/${shown.number}/file/`}>
              Download
            </Button>
            {document.can_edit && (
              <>
                <Button icon={<EditOutlined />} onClick={() => setEditing(true)}>
                  Edit details
                </Button>
                <Dropdown
                  trigger={["click"]}
                  menu={{
                    items: [
                      { key: "version", label: "Upload a new version", onClick: () => setAdding(true) },
                      { key: "again", label: "Process again", disabled: busy, onClick: () => reprocess.mutate(false) },
                      ...(latest.format === "pdf"
                        ? [{ key: "ocr", label: "Process again with text recognition on every page", disabled: busy, onClick: () => reprocess.mutate(true) }]
                        : []),
                      { type: "divider" as const },
                      {
                        key: "delete",
                        label: "Delete",
                        danger: true,
                        onClick: () =>
                          modal.confirm({
                            title: `Delete “${document.title}”?`,
                            content: "The file, all its versions and the extracted text are removed. This can't be undone.",
                            okText: "Delete",
                            okButtonProps: { danger: true },
                            onOk: () => remove.mutateAsync().catch(() => undefined),
                          }),
                      },
                    ],
                  }}
                >
                  <Button>More actions</Button>
                </Dropdown>
              </>
            )}
          </>
        }
      />
      {busy && (
        <Card size="small">
          <DocumentStatusTag version={latest} /> {latest.status === "queued" && "The document worker reads this file as soon as it is free."}
        </Card>
      )}
      {latest.status === "failed" && (
        <Alert
          type="error"
          showIcon
          title={`Version ${latest.number} could not be read`}
          description={latest.error}
          action={
            document.can_edit && (
              <Button size="small" loading={reprocess.isPending} onClick={() => reprocess.mutate(false)}>
                Try again
              </Button>
            )
          }
        />
      )}
      {shown.warnings.length > 0 && <Alert type="warning" showIcon title={shown.warnings.join(" ")} />}
      {shown.number !== document.current && hasText && (
        <Alert type="info" showIcon title={`You are looking at version ${shown.number}. Version ${document.current} is in use.`} />
      )}
      <div className="split">
        <Card size="small">
          <Tabs
            key={`${shown.number}-${shown.processed_at}-${place}`}
            defaultActiveKey={place !== undefined && hasText ? "text" : undefined}
            items={[
              ...(shown.preview_count ? [{ key: "preview", label: "Preview", children: <Preview id={id} version={shown} /> }] : []),
              {
                key: "text",
                label: "Extracted text",
                children: hasText ? <Content id={id} version={shown} place={place} /> : <Empty description="Nothing has been read from this file yet" />,
              },
              { key: "connections", label: "Connections", children: <DocumentConnections id={id} /> },
              {
                key: "versions",
                label: `Versions (${versions.data.length})`,
                children: <Versions document={document} rows={versions.data} shown={shown.number} onShow={setChosen} />,
              },
            ]}
          />
        </Card>
        <Details document={document} version={shown} />
      </div>
      {editing && <EditDialog document={document} onClose={() => setEditing(false)} />}
      {adding && <VersionDialog id={id} onClose={() => setAdding(false)} onAdded={() => setChosen(undefined)} />}
    </div>
  );
}

function searchText({ status, error, passages, is_partial }: NonNullable<DocumentDetail["search_index"]>) {
  if (status === "failed") return `Not searchable: ${error}`;
  if (status !== "ready") return "Being prepared";
  return `${passages} ${passages === 1 ? "passage" : "passages"}${is_partial ? ". The document is very long, so only its beginning can be found." : ""}`;
}

// ------------------------------------------------------------------ preview

function Preview({ id, version }: { id: number; version: DocumentVersion }) {
  const [page, setPage] = useState(1);
  const noun = version.page_kind === "slide" ? "Slide" : "Page";
  return (
    <div className="stack">
      <div className="toolbar" style={{ justifyContent: "center" }}>
        <Button icon={<LeftOutlined />} aria-label={`Previous ${noun.toLowerCase()}`} disabled={page <= 1} onClick={() => setPage(page - 1)} />
        <span>
          {noun}{" "}
          <InputNumber
            size="small"
            min={1}
            max={version.preview_count}
            value={page}
            onChange={(value) => value && setPage(value)}
            aria-label={noun}
            style={{ width: 70 }}
          />{" "}
          of {version.preview_count}
        </span>
        <Button icon={<RightOutlined />} aria-label={`Next ${noun.toLowerCase()}`} disabled={page >= version.preview_count} onClick={() => setPage(page + 1)} />
      </div>
      <img
        className="page-image"
        src={`/api/v1/documents/${id}/versions/${version.number}/pages/${page}/?v=${encodeURIComponent(version.processed_at ?? "")}`}
        alt={`${noun} ${page} of ${version.filename}`}
      />
    </div>
  );
}

// ------------------------------------------------------------------ extracted text

function Content({ id, version, place }: { id: number; version: DocumentVersion; place?: number }) {
  const base = `/documents/${id}/versions/${version.number}`;
  const [page, setPage] = useState(place === undefined ? 1 : Math.floor(place / BLOCKS_PER_PAGE) + 1);
  const [search, setSearch] = useState("");
  const [target, setTarget] = useState<number | null>(place ?? null);
  const stamp = version.processed_at;
  const outline = useQuery({ queryKey: ["document-outline", id, version.number, stamp], queryFn: () => api.get<OutlineItem[]>(`${base}/outline/`) });
  const query = useQuery({
    queryKey: ["document-blocks", id, version.number, stamp, page, search],
    queryFn: () => api.get<Page<Block>>(`${base}/blocks/?page_size=${BLOCKS_PER_PAGE}&page=${page}&search=${encodeURIComponent(search)}`),
    placeholderData: keepPreviousData,
  });
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (target === null || query.isPlaceholderData || !query.data) return;
    box.current?.querySelector(`[data-position="${target}"]`)?.scrollIntoView({ block: "start" });
    setTarget(null);
  }, [target, query.data, query.isPlaceholderData]);

  return (
    <div className="stack">
      <div className="toolbar">
        <SearchBox
          value={search}
          placeholder="Search in this document"
          onSearch={(value) => {
            setSearch(value.trim());
            setPage(1);
          }}
        />
        {!!outline.data?.length && (
          <Select
            showSearch={{ optionFilterProp: "label" }}
            placeholder="Go to a section"
            aria-label="Go to a section"
            style={{ minWidth: 220, maxWidth: "100%" }}
            value={null}
            onChange={(position: number | null) => {
              if (position === null) return;
              setSearch("");
              setPage(Math.floor(position / BLOCKS_PER_PAGE) + 1);
              setTarget(position);
            }}
            options={outline.data.map((item) => ({
              value: item.position,
              label: `${"\u2003".repeat((item.level ?? 1) - 1)}${item.marker} ${item.text}`,
            }))}
          />
        )}
      </div>
      <LoadError error={query.error} retry={() => void query.refetch()} />
      {query.isPending && <Skeleton active />}
      <div className="extracted" ref={box}>
        {query.data?.results.map((block, index, all) => (
          <div key={block.position} data-position={block.position} className={block.position === place ? "found" : undefined}>
            {block.page !== null && block.page !== all[index - 1]?.page && (
              <div className="page-mark">
                {version.page_kind === "slide" ? "Slide" : version.page_kind === "sheet" ? "Sheet" : "Page"} {block.page}
              </div>
            )}
            {search && block.section.length > 0 && <Typography.Text type="secondary">{block.section.join(" › ")}</Typography.Text>}
            <BlockView block={block} base={`/api/v1${base}`} />
          </div>
        ))}
        {query.data?.count === 0 && <Empty description={search ? "Not found in this document" : "No text was found"} />}
      </div>
      <Pagination align="center" current={page} pageSize={BLOCKS_PER_PAGE} total={query.data?.count} onChange={setPage} showSizeChanger={false} hideOnSinglePage />
    </div>
  );
}

function BlockView({ block, base }: { block: Block; base: string }) {
  if (block.kind === "heading")
    return (
      <Typography.Title level={Math.min((block.level ?? 1) + 2, 5) as 3 | 4 | 5} style={{ margin: "12px 0 4px" }}>
        {block.marker && `${block.marker} `}
        {block.text}
      </Typography.Title>
    );
  if (block.kind === "table" && block.table) {
    const { header, rows, range, formulas } = block.table;
    return (
      <figure>
        {range && <figcaption>Cells {range}</figcaption>}
        <div style={{ overflowX: "auto" }}>
          <table>
            {header.length > 0 && (
              <thead>
                <tr>
                  {header.map((cell, index) => (
                    <th key={index}>{cell}</th>
                  ))}
                </tr>
              </thead>
            )}
            <tbody>
              {rows.map((row, r) => (
                <tr key={r}>
                  {row.map((cell, c) => (
                    <td key={c}>{cell}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {Object.keys(formulas).length > 0 && (
          <details>
            <summary>{Object.keys(formulas).length} formulas</summary>
            {Object.entries(formulas).map(([cell, formula]) => (
              <div key={cell}>
                <code>
                  {cell}: {formula}
                </code>
              </div>
            ))}
          </details>
        )}
      </figure>
    );
  }
  if (block.kind === "image")
    return (
      <figure>
        <img src={`${base}/images/${block.image}/`} alt={block.text || "Image from the document"} loading="lazy" />
        {block.text && <figcaption>{block.text}</figcaption>}
      </figure>
    );
  if (block.kind === "list_item")
    return (
      <div style={{ display: "flex", gap: 8, paddingInlineStart: 16 * (block.level ?? 1) }}>
        <span>{block.marker}</span>
        <span>{block.text}</span>
      </div>
    );
  return (
    <p>
      {block.kind === "note" && <Tag>Note</Tag>}
      {block.marker && `${block.marker} `}
      {block.text}
    </p>
  );
}

// ------------------------------------------------------------------ versions

function Versions(props: { document: DocumentDetail; rows: DocumentVersion[]; shown: number; onShow: (version: number) => void }) {
  const { document, rows, shown, onShow } = props;
  const use = useAction((version: number) => api.post(`/documents/${document.id}/versions/${version}/make-current/`), {
    done: "Version in use changed",
    refresh: REFRESH,
  });
  return (
    <Table
      size="small"
      rowKey="number"
      dataSource={rows}
      pagination={{ pageSize: 10, hideOnSinglePage: true }}
      scroll={{ x: true }}
      columns={[
        {
          title: "Version",
          key: "number",
          render: (_, row) => (
            <>
              {row.number} {row.number === document.current && <Tag color="blue">In use</Tag>}
            </>
          ),
        },
        {
          title: "File",
          key: "file",
          render: (_, row) => (
            <>
              <span style={{ overflowWrap: "anywhere" }}>{row.filename}</span>
              {row.note && <div>{row.note}</div>}
            </>
          ),
        },
        { title: "Status", key: "status", render: (_, row) => <DocumentStatusTag version={row} /> },
        {
          title: "Uploaded",
          key: "created",
          render: (_, row) => (
            <>
              {dateTime(row.created_at)}
              <br />
              <Typography.Text type="secondary">{row.created_by}</Typography.Text>
            </>
          ),
        },
        {
          title: "",
          key: "actions",
          render: (_, row) => (
            <div className="toolbar">
              {row.number !== shown && (
                <Button size="small" onClick={() => onShow(row.number)}>
                  Show
                </Button>
              )}
              {document.can_edit && row.number !== document.current && row.processed_at && (
                <Button size="small" onClick={() => use.mutate(row.number)}>
                  Use this version
                </Button>
              )}
            </div>
          ),
        },
      ]}
    />
  );
}

function VersionDialog({ id, onClose, onAdded }: { id: number; onClose: () => void; onAdded: () => void }) {
  const [file, setFile] = useState<File>();
  const { data: options } = useDocumentOptions();
  const send = useAction(
    async (note: string) => api.post(`/documents/${id}/versions/`, { upload: await uploadFile(file!, () => undefined, undefined, "/document-uploads/"), note }),
    {
      done: "New version uploaded",
      refresh: REFRESH,
      onSuccess: () => {
        onAdded();
        onClose();
      },
    },
  );
  return (
    <Modal open title="Upload a new version" footer={null} onCancel={onClose} mask={{ closable: false }}>
      <Typography.Paragraph>It replaces the version in use once it has been read. Earlier versions are kept.</Typography.Paragraph>
      <Form layout="vertical" onFinish={({ note }: { note?: string }) => send.mutate(note ?? "")} disabled={send.isPending}>
        <Form.Item label="File" htmlFor="version-file" required>
          <input id="version-file" type="file" accept={options?.extensions.join(",")} onChange={(event) => setFile(event.target.files?.[0])} disabled={send.isPending} />
        </Form.Item>
        <Form.Item name="note" label="What changed">
          <Input maxLength={300} />
        </Form.Item>
        <Button type="primary" htmlType="submit" icon={<UploadOutlined />} disabled={!file} loading={send.isPending}>
          Upload version
        </Button>
      </Form>
    </Modal>
  );
}

// ------------------------------------------------------------------ details

const PROPERTY: Record<string, string> = { title: "Title in the file", subject_line: "Subject line", subject: "Subject in the file", keywords: "Keywords" };

function Details({ document, version }: { document: DocumentDetail; version: DocumentVersion }) {
  const { data: options } = useDocumentOptions();
  const change = useAction(({ base, action }: { base: number; action: "add" | "remove" }) => api.post<KnowledgeBase>(`/knowledge-bases/${base}/${action}/`, { documents: [document.id] }), { refresh: REFRESH });
  const mine = options?.knowledge_bases ?? [];
  const missing = mine.filter((base) => !document.knowledge_bases.some((item) => item.id === base.id));
  const rows: [string, React.ReactNode][] = [
    [
      "Category",
      <>
        {document.category_name ?? "Not categorized"}{" "}
        {document.category_confidence !== null && (
          <Tooltip title={`Phrases found: ${document.category_evidence.join(", ")}`}>
            <Tag tabIndex={0} color={document.category_confidence < 0.6 ? "warning" : "default"}>
              {document.category_confidence < 0.6 ? "Suggested, please check" : "Suggested"}
            </Tag>
          </Tooltip>
        )}
      </>,
    ],
    ["Reference", document.reference],
    ["Author", document.author],
    ["Document date", document.document_date && new Date(`${document.document_date}T00:00`).toLocaleDateString(undefined, { dateStyle: "medium" })],
    ["Description", document.description],
    ["Tags", document.tags.length ? document.tags.map((tag) => <Link key={tag} to={`/documents?tag=${encodeURIComponent(tag)}`}><Tag>{tag}</Tag></Link>) : ""],
    [
      "Who can see it",
      document.visibility === "department"
        ? [document.department_name, ...document.shared_department_names].join(", ")
        : document.visibility === "private"
          ? "Only the owner"
          : VISIBILITY.organization.label,
    ],
    ["Owner", document.owner],
    ["Folder", document.source_path],
    ["Words", version.processed_at && number(version.word_count)],
    ["Search", document.search_index && version.number === document.current && searchText(document.search_index)],
    [
      "Text recognition",
      version.ocr_pages > 0 && `${version.ocr_pages} ${version.ocr_pages === 1 ? "page" : "pages"}${version.ocr_confidence === null ? "" : `, ${number(version.ocr_confidence)}% average confidence`}`,
    ],
    ["Page header", version.headers.join("; ")],
    ["Page footer", version.footers.join("; ")],
    ...Object.entries(PROPERTY).map(([key, label]): [string, React.ReactNode] => [label, version.metadata[key]]),
  ];
  return (
    <Flex vertical gap={16}>
      <Card size="small" title="Details">
        <Descriptions
          column={1}
          size="small"
          layout="vertical"
          colon={false}
          items={rows.filter(([, value]) => value).map(([label, children]) => ({ key: label, label, children: <span style={{ overflowWrap: "anywhere" }}>{children}</span> }))}
        />
      </Card>
      <Card size="small" title="Knowledge bases">
        <Flex vertical gap={8}>
          {document.knowledge_bases.length === 0 && <Typography.Text type="secondary">Not in any knowledge base</Typography.Text>}
          {document.knowledge_bases.map((base) => (
            <div key={base.id} className="toolbar spread">
              <Link to={`/knowledge-bases/${base.id}`}>{base.name}</Link>
              {mine.some((item) => item.id === base.id) && (
                <Button size="small" type="text" aria-label={`Remove from ${base.name}`} onClick={() => change.mutate({ base: base.id, action: "remove" })}>
                  Remove
                </Button>
              )}
            </div>
          ))}
          {missing.length > 0 && (
            <Select
              value={null}
              placeholder="Add to a knowledge base"
              aria-label="Add to a knowledge base"
              onChange={(base: number | null) => base !== null && change.mutate({ base, action: "add" })}
              options={missing.map((base) => ({ value: base.id, label: base.name }))}
            />
          )}
        </Flex>
      </Card>
    </Flex>
  );
}

function EditDialog({ document, onClose }: { document: DocumentDetail; onClose: () => void }) {
  const categories = useCategories();
  const [form] = Form.useForm();
  const save = useAction((body: object) => api.patch(`/documents/${document.id}/`, body), { done: "Details saved", refresh: [...REFRESH, "categories"], onSuccess: onClose });
  return (
    <Modal open title="Edit details" okText="Save" confirmLoading={save.isPending} onOk={() => form.submit()} onCancel={onClose}>
      <Form
        form={form}
        layout="vertical"
        initialValues={{ ...document, department: document.department ?? undefined, category: document.category ?? undefined }}
        onFinish={(values) => {
          const body: Record<string, unknown> = {
            title: values.title,
            reference: values.reference ?? "",
            author: values.author ?? "",
            document_date: values.document_date || null,
            description: values.description ?? "",
            tags: values.tags ?? [],
            ...placementValues(values),
          };
          // An unchanged suggestion stays a suggestion.
          if ((values.category ?? null) !== document.category) body.category = values.category ?? null;
          save.mutate(body);
        }}
      >
        <Form.Item name="title" label="Title" rules={[{ required: true, whitespace: true, message: "Enter a title" }]}>
          <Input maxLength={300} />
        </Form.Item>
        <Form.Item name="category" label="Category">
          <Select allowClear showSearch={{ optionFilterProp: "label" }} placeholder="Not categorized" options={categories.data?.map((item) => ({ value: item.id, label: item.name }))} />
        </Form.Item>
        <Form.Item name="reference" label="Reference">
          <Input maxLength={120} />
        </Form.Item>
        <Form.Item name="author" label="Author">
          <Input maxLength={200} />
        </Form.Item>
        <Form.Item name="document_date" label="Document date">
          <Input type="date" />
        </Form.Item>
        <Form.Item name="tags" label="Tags">
          <TagsInput />
        </Form.Item>
        <Form.Item name="description" label="Description">
          <Input.TextArea rows={3} maxLength={2000} />
        </Form.Item>
        <PlacementFields />
      </Form>
    </Modal>
  );
}
