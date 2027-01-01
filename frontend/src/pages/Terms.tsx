import { PlusOutlined } from "@ant-design/icons";
import { Button, Empty, Form, Input, Modal, Popconfirm, Table, Tabs, Tag, Typography } from "antd";
import { useState } from "react";
import { api } from "../api/client";
import { useAction } from "../api/hooks";
import { useTerms, useTermSuggestions, type Term, type TermSuggestion } from "../api/styles";
import { LoadError, PageHeader } from "../components/common";
import { SearchBox } from "../components/documents";
import { DepartmentField, ListInput, styleAudience, useMayManageStyles, useOnlyDepartment } from "../components/styles";

const REFRESH = ["terms"];

export function TermsPage() {
  const manage = useMayManageStyles();
  const [editing, setEditing] = useState<Partial<Term> | null>(null);
  const approved = <TermTable onEdit={setEditing} />;
  return (
    <div className="stack">
      <PageHeader
        title="Terminology"
        note="The words your organization has decided on. New texts use them, and a check points out the others."
        actions={
          manage && (
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing({})}>
              New term
            </Button>
          )
        }
      />
      {manage ? (
        <Tabs
          items={[
            { key: "approved", label: "Approved terms", children: approved },
            { key: "suggestions", label: "Found in documents", children: <Suggestions onApprove={setEditing} /> },
          ]}
        />
      ) : (
        approved
      )}
      {editing && <TermDialog term={editing} onClose={() => setEditing(null)} />}
    </div>
  );
}

const Words = ({ items }: { items: string[] }) => (
  <div style={{ maxWidth: 320 }}>
    {items.map((item) => (
      <Tag key={item} style={{ marginBottom: 4 }}>
        {item}
      </Tag>
    ))}
  </div>
);

function TermTable({ onEdit }: { onEdit: (term: Term) => void }) {
  const query = useTerms();
  const [search, setSearch] = useState("");
  const remove = useAction((id: number) => api.delete(`/terms/${id}/`), { done: "Term deleted", refresh: REFRESH });
  const wanted = search.toLowerCase();
  const rows = query.data?.filter((row) => row.status === "approved" && [row.term, row.abbreviation, ...row.avoid].some((item) => item.toLowerCase().includes(wanted)));
  return (
    <div className="stack">
      <LoadError error={query.error} retry={() => void query.refetch()} />
      <SearchBox value={search} placeholder="Search the terms" onSearch={(value) => setSearch(value.trim())} />
      <Table
        rowKey="id"
        size="middle"
        loading={query.isPending}
        dataSource={rows}
        scroll={{ x: "max-content" }}
        pagination={{ pageSize: 25, hideOnSinglePage: true, showSizeChanger: false }}
        locale={{ emptyText: <Empty description={search ? "No term matches" : "No approved terms yet"} /> }}
        columns={[
          {
            title: "Term",
            key: "term",
            render: (_, row) => (
              <div style={{ maxWidth: 360 }}>
                <strong>{row.term}</strong>
                {row.note && <div>{row.note}</div>}
              </div>
            ),
          },
          { title: "Abbreviation", dataIndex: "abbreviation" },
          { title: "Use it instead of", key: "avoid", render: (_, row) => <Words items={row.avoid} /> },
          { title: "For", key: "department", render: (_, row) => styleAudience(row) },
          {
            title: "",
            key: "actions",
            render: (_, row) =>
              row.can_edit && (
                <div className="toolbar" style={{ flexWrap: "nowrap" }}>
                  <Button size="small" onClick={() => onEdit(row)} aria-label={`Edit ${row.term}`}>
                    Edit
                  </Button>
                  <Popconfirm title={`Delete “${row.term}”?`} onConfirm={() => remove.mutate(row.id)}>
                    <Button size="small" danger aria-label={`Delete ${row.term}`}>
                      Delete
                    </Button>
                  </Popconfirm>
                </div>
              ),
          },
        ]}
      />
    </div>
  );
}

function Suggestions({ onApprove }: { onApprove: (term: Partial<Term>) => void }) {
  const [search, setSearch] = useState("");
  const only = useOnlyDepartment();
  const query = useTermSuggestions(true, search);
  const reject = useAction((row: TermSuggestion) => api.post("/terms/", { term: row.term, status: "rejected", department: only ?? null }), { refresh: REFRESH });
  return (
    <div className="stack">
      <Typography.Text type="secondary">
        Word groups and abbreviations that several of your documents share. Those that are written in different ways come first. New documents appear here within a few minutes.
      </Typography.Text>
      <LoadError error={query.error} retry={() => void query.refetch()} />
      <SearchBox value={search} placeholder="Search the suggestions" onSearch={(value) => setSearch(value.trim())} />
      <Table<TermSuggestion>
        rowKey="term"
        size="middle"
        loading={query.isPending}
        dataSource={query.data}
        scroll={{ x: "max-content" }}
        pagination={{ pageSize: 25, hideOnSinglePage: true, showSizeChanger: false }}
        locale={{ emptyText: <Empty description="Nothing found" /> }}
        columns={[
          { title: "Term", key: "term", render: (_, row) => <strong>{row.term}</strong> },
          { title: "Abbreviation", dataIndex: "abbreviation" },
          { title: "Also written as", key: "avoid", render: (_, row) => <Words items={row.avoid} /> },
          { title: "Documents", dataIndex: "documents", align: "right" },
          {
            title: "",
            key: "actions",
            render: (_, row) => (
              <div className="toolbar" style={{ flexWrap: "nowrap" }}>
                <Button size="small" type="primary" onClick={() => onApprove({ term: row.term, abbreviation: row.abbreviation, avoid: row.avoid })} aria-label={`Approve ${row.term}`}>
                  Approve
                </Button>
                <Button size="small" onClick={() => reject.mutate(row)} aria-label={`${row.term} is not a term`}>
                  Not a term
                </Button>
              </div>
            ),
          },
        ]}
      />
    </div>
  );
}

function TermDialog({ term, onClose }: { term: Partial<Term>; onClose: () => void }) {
  const [form] = Form.useForm();
  const only = useOnlyDepartment();
  const save = useAction(
    (values: Record<string, unknown>) => {
      const body = { term: values.term, abbreviation: values.abbreviation ?? "", avoid: values.avoid ?? [], note: values.note ?? "", department: values.department ?? null, status: "approved" };
      return term.id ? api.patch(`/terms/${term.id}/`, body) : api.post("/terms/", body);
    },
    { done: "Term saved", refresh: REFRESH, onSuccess: onClose },
  );
  return (
    <Modal open title={term.id ? "Edit term" : "New term"} okText="Save" confirmLoading={save.isPending} onOk={() => form.submit()} onCancel={onClose}>
      <Form form={form} layout="vertical" initialValues={{ ...term, department: term.department ?? only }} onFinish={(values) => save.mutate(values)}>
        <Form.Item name="term" label="Term" rules={[{ required: true, whitespace: true, message: "Enter the term" }]} extra="Exactly as it should be written">
          <Input maxLength={120} />
        </Form.Item>
        <Form.Item name="abbreviation" label="Abbreviation">
          <Input maxLength={20} />
        </Form.Item>
        <Form.Item name="avoid" label="Use it instead of" extra="Other spellings and words that should not be used">
          <ListInput placeholder="Type a word and press Enter" />
        </Form.Item>
        <Form.Item name="note" label="Note">
          <Input maxLength={500} placeholder="For example what it means" />
        </Form.Item>
        <DepartmentField />
      </Form>
    </Modal>
  );
}
