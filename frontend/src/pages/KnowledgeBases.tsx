import { PlusOutlined } from "@ant-design/icons";
import { Button, Card, Empty, Form, Input, Modal, Select, Skeleton, Tag, Typography } from "antd";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../api/client";
import { useAction, useCan, useDocumentOptions, useKnowledgeBases } from "../api/hooks";
import type { KnowledgeBase } from "../api/types";
import { LoadError, PageHeader } from "../components/common";
import { PlacementFields, VISIBILITY, placementValues } from "../components/documents";

export const KIND: Record<KnowledgeBase["kind"], string> = {
  domain: "Subject area",
  department: "Department",
  project: "Project",
  category: "Document category",
};

export const audience = (base: KnowledgeBase) => (base.visibility === "department" ? base.department_name : VISIBILITY.organization.label);

export const documentCount = (count: number) => `${count} ${count === 1 ? "document" : "documents"}`;

export function KnowledgeBasesPage() {
  const can = useCan();
  const navigate = useNavigate();
  const query = useKnowledgeBases();
  const options = useDocumentOptions();
  const [creating, setCreating] = useState(false);
  // A department administrator without a department has nowhere to put one.
  const mayCreate = can("knowledge.manage") && (can("documents.manage_all") || !!options.data?.own_departments.length);
  return (
    <div className="stack">
      <PageHeader
        title="Knowledge bases"
        note="Collections of approved documents that answers and new documents will be based on"
        actions={
          mayCreate && (
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)}>
              New knowledge base
            </Button>
          )
        }
      />
      <LoadError error={query.error} retry={() => void query.refetch()} />
      {query.isPending && <Skeleton active />}
      {query.data?.length === 0 && <Empty description={mayCreate ? "No knowledge bases yet. Create one, then add documents." : "No knowledge base is shared with you yet"} />}
      <div className="tiles" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))" }}>
        {query.data?.map((base) => (
          <Card key={base.id} size="small" title={<Link to={`/knowledge-bases/${base.id}`}>{base.name}</Link>} extra={<Tag>{KIND[base.kind]}</Tag>}>
            <Typography.Paragraph ellipsis={{ rows: 2 }} type={base.description ? undefined : "secondary"}>
              {base.description || "No description"}
            </Typography.Paragraph>
            <Typography.Text type="secondary">
              {documentCount(base.document_count)} · {audience(base)}
            </Typography.Text>
          </Card>
        ))}
      </div>
      {creating && (
        <KnowledgeBaseDialog
          onClose={() => setCreating(false)}
          onSaved={(base) => {
            setCreating(false);
            navigate(`/knowledge-bases/${base.id}`);
          }}
        />
      )}
    </div>
  );
}

export function KnowledgeBaseDialog({ base, onClose, onSaved }: { base?: KnowledgeBase; onClose: () => void; onSaved: (base: KnowledgeBase) => void }) {
  const [form] = Form.useForm();
  const can = useCan();
  const { data: options } = useDocumentOptions();
  const save = useAction(
    (body: object) => (base ? api.patch<KnowledgeBase>(`/knowledge-bases/${base.id}/`, body) : api.post<KnowledgeBase>("/knowledge-bases/", body)),
    { done: base ? "Knowledge base saved" : "Knowledge base created", refresh: ["knowledge-bases", "document-options"], onSuccess: onSaved },
  );
  if (!options) return null;
  const only = options.own_departments.length === 1 ? options.own_departments[0] : undefined;
  return (
    <Modal open title={base ? "Edit knowledge base" : "New knowledge base"} okText="Save" confirmLoading={save.isPending} onOk={() => form.submit()} onCancel={onClose}>
      <Form
        form={form}
        layout="vertical"
        initialValues={base ? { ...base, department: base.department ?? undefined } : { kind: "domain", visibility: "organization", department: only }}
        onFinish={(values) => save.mutate({ name: values.name, description: values.description ?? "", kind: values.kind, ...placementValues(values) })}
      >
        <Form.Item name="name" label="Name" rules={[{ required: true, whitespace: true, message: "Enter a name" }]}>
          <Input maxLength={120} />
        </Form.Item>
        <Form.Item name="description" label="Description">
          <Input.TextArea rows={2} maxLength={2000} />
        </Form.Item>
        <Form.Item name="kind" label="Organized by">
          <Select options={Object.entries(KIND).map(([value, label]) => ({ value, label }))} />
        </Form.Item>
        <PlacementFields allowPrivate={false} needsDepartment={!can("documents.manage_all")} />
      </Form>
    </Modal>
  );
}
