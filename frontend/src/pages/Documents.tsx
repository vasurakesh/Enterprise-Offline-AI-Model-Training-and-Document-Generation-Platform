import { UploadOutlined } from "@ant-design/icons";
import { App, Button, Form, Modal, Select } from "antd";
import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { api } from "../api/client";
import { useAction, useCan, useCategories, useDocumentOptions, useDocuments, useKnowledgeBases } from "../api/hooks";
import type { KnowledgeBase } from "../api/types";
import { LoadError, PageHeader } from "../components/common";
import { DocumentTable, SearchBox, TagsInput } from "../components/documents";

type BulkResult = { changed: number; skipped: number };
const FILTERS = ["search", "status", "category", "knowledge_base", "type", "tag", "mine", "ordering"] as const;

export function DocumentsPage() {
  const can = useCan();
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  // Filters live in the address, so that a filtered list can be bookmarked and Back works.
  const [params, setParams] = useSearchParams();
  const [selected, setSelected] = useState<number[]>([]);
  const [dialog, setDialog] = useState<"category" | "tag" | "base" | null>(null);
  const categories = useCategories();
  const bases = useKnowledgeBases();
  const options = useDocumentOptions();
  const page = Number(params.get("page") ?? 1);
  const query = useDocuments({ page, ...Object.fromEntries(FILTERS.map((key) => [key, params.get(key) ?? undefined])) });

  function filter(key: string, value: string | undefined) {
    setParams((old) => {
      const next = new URLSearchParams(old);
      if (value) next.set(key, value);
      else next.delete(key);
      if (key !== "page") next.delete("page");
      return next;
    });
  }
  const done = () => {
    setSelected([]);
    setDialog(null);
  };
  const bulk = useAction((body: object) => api.post<BulkResult>("/documents/bulk/", { documents: selected, ...body }), {
    refresh: ["documents", "document", "knowledge-bases"],
    onSuccess: ({ changed, skipped }) => {
      message.success(`${changed} changed${skipped ? `, ${skipped} skipped because they are busy or not yours to change` : ""}`);
      done();
    },
  });
  const addToBase = useAction((id: number) => api.post<KnowledgeBase>(`/knowledge-bases/${id}/add/`, { documents: selected }), {
    done: "Added to the knowledge base",
    refresh: ["documents", "document", "knowledge-bases"],
    onSuccess: done,
  });
  const filtered = FILTERS.some((key) => key !== "ordering" && params.get(key));
  const select = (key: string, placeholder: string, items: { value: string; label: string }[], width = 170) => (
    <Select
      allowClear
      showSearch={{ optionFilterProp: "label" }}
      placeholder={placeholder}
      aria-label={placeholder}
      style={{ width }}
      value={params.get(key) ?? undefined}
      onChange={(value?: string) => filter(key, value)}
      options={items}
    />
  );

  return (
    <div className="stack">
      <PageHeader
        title="Documents"
        actions={
          <>
            {can("documents.manage_all") && <Button onClick={() => navigate("/documents/categories")}>Categories</Button>}
            <Button type="primary" icon={<UploadOutlined />} onClick={() => navigate("/documents/upload")}>
              Upload
            </Button>
          </>
        }
      />
      <LoadError error={query.error} retry={() => void query.refetch()} />
      <div className="toolbar">
        <SearchBox value={params.get("search") ?? ""} onSearch={(value) => filter("search", value.trim())} placeholder="Search title, reference, file name" />
        {select("category", "Any category", [
          { value: "none", label: "Not categorized" },
          ...(categories.data ?? []).map((item) => ({ value: String(item.id), label: item.name })),
        ])}
        {select("status", "Any status", [
          { value: "busy", label: "In progress" },
          { value: "ready", label: "Ready" },
          { value: "failed", label: "Failed" },
        ], 130)}
        {select("type", "Any type", [
          { value: "document", label: "Text documents" },
          { value: "spreadsheet", label: "Spreadsheets" },
          { value: "presentation", label: "Presentations" },
          { value: "image", label: "Images" },
          { value: "web", label: "Web pages" },
          { value: "data", label: "Data files" },
        ], 150)}
        {select("knowledge_base", "Any knowledge base", (bases.data ?? []).map((item) => ({ value: String(item.id), label: item.name })))}
        {select("mine", "Any owner", [{ value: "true", label: "Uploaded by me" }], 150)}
        {select("ordering", "Newest first", [
          { value: "oldest", label: "Oldest first" },
          { value: "title", label: "By title" },
          { value: "date", label: "By document date" },
        ], 160)}
        {params.get("tag") && <Button onClick={() => filter("tag", undefined)}>Tag: {params.get("tag")} ✕</Button>}
      </div>
      {selected.length > 0 && (
        <div className="toolbar" role="group" aria-label="Actions for selected documents">
          <strong>{selected.length} selected</strong>
          <Button onClick={() => setDialog("category")}>Set category</Button>
          <Button onClick={() => setDialog("tag")}>Add tags</Button>
          {!!options.data?.knowledge_bases.length && <Button onClick={() => setDialog("base")}>Add to knowledge base</Button>}
          <Button onClick={() => bulk.mutate({ action: "reprocess" })}>Process again</Button>
          <Button
            danger
            onClick={() =>
              modal.confirm({
                title: `Delete ${selected.length} ${selected.length === 1 ? "document" : "documents"}?`,
                content: "The files, all their versions and their extracted text are removed. This can't be undone.",
                okText: "Delete",
                okButtonProps: { danger: true },
                onOk: () => bulk.mutateAsync({ action: "delete" }).catch(() => undefined),
              })
            }
          >
            Delete
          </Button>
          <Button type="text" onClick={() => setSelected([])}>
            Clear
          </Button>
        </div>
      )}
      <DocumentTable
        rows={query.data?.results}
        total={query.data?.count}
        page={page}
        onPage={(value) => filter("page", value > 1 ? String(value) : undefined)}
        loading={query.isPending || query.isPlaceholderData}
        selected={selected}
        onSelect={setSelected}
        canSelect={(row) => row.can_edit || !!options.data?.knowledge_bases.length}
        empty={filtered ? "No document matches these filters" : "No documents yet. Upload the first ones."}
      />
      <Modal
        open={dialog !== null}
        title={dialog === "category" ? "Set category" : dialog === "tag" ? "Add tags" : "Add to knowledge base"}
        footer={null}
        onCancel={() => setDialog(null)}
        destroyOnHidden
      >
        <Form
          layout="vertical"
          onFinish={(values: { category?: number; tags?: string[]; base?: number }) => {
            if (dialog === "category") bulk.mutate({ action: "category", category: values.category ?? null });
            else if (dialog === "tag") bulk.mutate({ action: "tag", tags: values.tags });
            else addToBase.mutate(values.base!);
          }}
        >
          {dialog === "category" && (
            <Form.Item name="category" label="Category">
              <Select allowClear placeholder="Not categorized" options={categories.data?.map((item) => ({ value: item.id, label: item.name }))} />
            </Form.Item>
          )}
          {dialog === "tag" && (
            <Form.Item name="tags" label="Tags" rules={[{ required: true, message: "Enter at least one tag" }]}>
              <TagsInput />
            </Form.Item>
          )}
          {dialog === "base" && (
            <Form.Item name="base" label="Knowledge base" rules={[{ required: true, message: "Choose a knowledge base" }]}>
              <Select options={options.data?.knowledge_bases.map((item) => ({ value: item.id, label: item.name }))} />
            </Form.Item>
          )}
          <Button type="primary" htmlType="submit" loading={bulk.isPending || addToBase.isPending}>
            Apply
          </Button>
        </Form>
      </Modal>
    </div>
  );
}
