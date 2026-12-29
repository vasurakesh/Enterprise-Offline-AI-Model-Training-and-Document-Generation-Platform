import { PlusOutlined } from "@ant-design/icons";
import { Button, Form, Input, Modal, Popconfirm, Select, Table, Tag } from "antd";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { useAction, useCategories } from "../api/hooks";
import type { DocumentCategory } from "../api/types";
import { LoadError, PageHeader } from "../components/common";

const REFRESH = ["categories", "documents", "document"];

export function CategoriesPage() {
  const query = useCategories();
  const [form] = Form.useForm<DocumentCategory>();
  const [editing, setEditing] = useState<DocumentCategory | "new" | null>(null);
  const save = useAction(
    (values: DocumentCategory) =>
      editing === "new"
        ? api.post("/document-categories/", { ...values, slug: values.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || `category-${Date.now()}` })
        : api.patch(`/document-categories/${(editing as DocumentCategory).id}/`, values),
    { done: "Category saved", refresh: REFRESH, onSuccess: () => setEditing(null) },
  );
  const remove = useAction((id: number) => api.delete(`/document-categories/${id}/`), { done: "Category deleted", refresh: REFRESH });

  return (
    <div className="stack">
      <PageHeader
        title="Document categories"
        note="A document gets the category whose phrases fit it best. Phrases near the top and in headings count more."
        actions={
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing("new")}>
            New category
          </Button>
        }
      />
      <LoadError error={query.error} retry={() => void query.refetch()} />
      <Table
        rowKey="id"
        size="middle"
        loading={query.isPending}
        dataSource={query.data}
        pagination={false}
        scroll={{ x: "max-content" }}
        columns={[
          { title: "Category", key: "name", render: (_, row) => <strong>{row.name}</strong> },
          {
            title: "Phrases",
            key: "phrases",
            width: "50%",
            render: (_, row) => (
              <div style={{ minWidth: 260 }}>
                {row.phrases.map((phrase) => (
                  <Tag key={phrase} style={{ marginBottom: 4 }}>
                    {phrase}
                  </Tag>
                ))}
              </div>
            ),
          },
          { title: "Documents", key: "count", align: "right", render: (_, row) => <Link to={`/documents?category=${row.id}`}>{row.document_count}</Link> },
          {
            title: "",
            key: "actions",
            render: (_, row) => (
              <div className="toolbar" style={{ flexWrap: "nowrap" }}>
                <Button size="small" onClick={() => setEditing(row)} aria-label={`Edit ${row.name}`}>
                  Edit
                </Button>
                <Popconfirm title={`Delete ${row.name}?`} description="Its documents become uncategorized." onConfirm={() => remove.mutate(row.id)}>
                  <Button size="small" danger aria-label={`Delete ${row.name}`}>
                    Delete
                  </Button>
                </Popconfirm>
              </div>
            ),
          },
        ]}
      />
      {editing && (
        <Modal open title={editing === "new" ? "New category" : `Edit ${editing.name}`} okText="Save" confirmLoading={save.isPending} onOk={() => form.submit()} onCancel={() => setEditing(null)}>
          <Form form={form} layout="vertical" initialValues={editing === "new" ? { phrases: [] } : editing} onFinish={(values) => save.mutate(values)}>
            <Form.Item name="name" label="Name" rules={[{ required: true, whitespace: true, message: "Enter a name" }]}>
              <Input maxLength={80} />
            </Form.Item>
            <Form.Item name="description" label="Description">
              <Input maxLength={300} />
            </Form.Item>
            <Form.Item name="phrases" label="Phrases" extra="Words or sentences that are typical for this category. Changes apply the next time a document is processed.">
              <Select mode="tags" open={false} suffixIcon={null} tokenSeparators={[","]} placeholder="Type a phrase and press Enter" />
            </Form.Item>
          </Form>
        </Modal>
      )}
    </div>
  );
}
