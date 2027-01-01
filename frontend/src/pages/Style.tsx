import { EditOutlined, FormOutlined, PlusOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Card, Input, Modal, Popconfirm, Progress, Result, Skeleton, Switch, Table, Tabs, Tag, Typography } from "antd";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { ApiError, api } from "../api/client";
import { useAction, useCan, useDocuments } from "../api/hooks";
import { placeLink } from "../api/retrieval";
import { useRuleKinds, useStyle, useStyleDocuments, useStyleVersion, useStyleVersions, type RuleValue, type StyleProfileDetail, type StyleRule, type StyleVersion } from "../api/styles";
import { LoadError, PageHeader } from "../components/common";
import { DocumentTable, LinkButton, SearchBox } from "../components/documents";
import { RuleDialog, StyleDialog, styleAudience } from "../components/styles";
import { dateTime, number } from "../format";

const REFRESH = ["styles"];
const STATUS = { draft: { label: "Draft", color: "warning" }, approved: { label: "In use", color: "success" }, retired: { label: "Earlier version", color: "default" } } as const;

export function StylePage() {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const can = useCan();
  const { modal } = App.useApp();
  const [address, setAddress] = useSearchParams();
  const [editing, setEditing] = useState(false);
  const query = useStyle(id);
  const profile = query.data;
  const shown = Number(address.get("version")) || profile?.draft || profile?.approved;
  const version = useStyleVersion(id, shown);
  const client = useQueryClient();
  // What was deleted must not be loaded again with the rest.
  const remove = useAction(() => api.delete(`/style-profiles/${id}/`).then(() => client.removeQueries({ queryKey: ["styles", id] })), { done: "Writing style deleted", refresh: REFRESH, onSuccess: () => navigate("/styles") });

  if (query.error instanceof ApiError && query.error.status === 404)
    return <Result status="404" title="This writing style does not exist, or you don't have access to it" extra={<Link to="/styles">All writing styles</Link>} />;
  if (query.error) return <LoadError error={query.error} retry={() => void query.refetch()} />;
  if (!profile) return <Skeleton active />;
  const open = (values: Record<string, string>) => setAddress(values, { replace: true });

  const rules = (
    <div className="stack">
      <LoadError error={version.error} retry={() => void version.refetch()} />
      {shown && version.isPending && <Skeleton active />}
      {!shown && <NoRules profile={profile} onDocuments={() => open({ tab: "documents" })} />}
      {version.data && <Rules profile={profile} version={version.data} />}
    </div>
  );
  return (
    <div className="stack">
      <PageHeader
        title={profile.name}
        note={[profile.approved ? `Version ${profile.approved} in use` : "Not in use yet", profile.category_name && `Category ${profile.category_name}`, styleAudience(profile)].filter(Boolean).join(" · ")}
        actions={
          <>
            {profile.approved && can("models.use") && (
              <LinkButton to={`/write?style=${id}`} type={profile.draft ? undefined : "primary"} icon={<FormOutlined />}>
                Write in this style
              </LinkButton>
            )}
            {profile.can_edit && (
              <>
                <Button onClick={() => setEditing(true)}>Edit</Button>
                <Button
                  danger
                  onClick={() =>
                    modal.confirm({
                      title: `Delete “${profile.name}”?`,
                      content: "All its versions are deleted. The documents stay in the repository.",
                      okText: "Delete",
                      okButtonProps: { danger: true },
                      onOk: () => remove.mutateAsync().catch(() => undefined),
                    })
                  }
                >
                  Delete
                </Button>
              </>
            )}
          </>
        }
      />
      {profile.description && <Typography.Paragraph style={{ margin: 0 }}>{profile.description}</Typography.Paragraph>}
      <Analysis profile={profile} />
      {profile.can_edit ? (
        <Tabs
          activeKey={address.get("tab") ?? "rules"}
          onChange={(tab) => open({ tab })}
          items={[
            { key: "rules", label: "Rules", children: rules },
            { key: "documents", label: `Documents (${profile.document_count})`, children: <Documents profile={profile} version={version.data} /> },
            { key: "versions", label: "Versions", children: <Versions profile={profile} onOpen={(value) => open({ version: String(value) })} /> },
          ]}
        />
      ) : (
        rules
      )}
      {editing && <StyleDialog profile={profile} onClose={() => setEditing(false)} onSaved={() => setEditing(false)} />}
    </div>
  );
}

function useAnalyze(id: number) {
  return useAction(() => api.post(`/style-profiles/${id}/analyze/`), { refresh: REFRESH });
}

function Analysis({ profile }: { profile: StyleProfileDetail }) {
  const analyze = useAnalyze(profile.id);
  if (profile.analysis === "failed")
    return (
      <Alert
        type="error"
        showIcon
        title={profile.analysis_error}
        action={
          <Button size="small" loading={analyze.isPending} onClick={() => analyze.mutate()}>
            Try again
          </Button>
        }
      />
    );
  if (profile.analysis === "idle") return null;
  return (
    <Card size="small">
      <Typography.Text>{profile.analysis === "queued" ? "Waiting to read the documents" : "Reading the documents and looking for what they have in common"}</Typography.Text>
      <Progress percent={profile.analysis_progress} aria-label="Analysis" />
    </Card>
  );
}

function NoRules({ profile, onDocuments }: { profile: StyleProfileDetail; onDocuments: () => void }) {
  const analyze = useAnalyze(profile.id);
  const draft = useAction(() => api.post(`/style-profiles/${profile.id}/draft/`), { refresh: REFRESH });
  if (profile.analysis === "queued" || profile.analysis === "running") return null;
  const some = profile.document_count > 0;
  return (
    <Result
      icon={null}
      title="No rules yet"
      subTitle={some ? "Let the platform read the documents and find what they have in common, or write the rules yourself." : "Add documents that show this style, or write the rules yourself."}
      extra={[
        <Button key="main" type="primary" loading={analyze.isPending} onClick={() => (some ? analyze.mutate() : onDocuments())}>
          {some ? "Analyze the documents" : "Choose documents"}
        </Button>,
        <Button key="own" loading={draft.isPending} onClick={() => draft.mutate()}>
          Write rules
        </Button>,
      ]}
    />
  );
}

// ------------------------------------------------------------------ rules

function Rules({ profile, version }: { profile: StyleProfileDetail; version: StyleVersion }) {
  const { id } = profile;
  const navigate = useNavigate();
  const kinds = useRuleKinds();
  const [adding, setAdding] = useState(false);
  const [approving, setApproving] = useState(false);
  const draft = version.status === "draft";
  const start = useAction(() => api.post<StyleVersion>(`/style-profiles/${id}/draft/`), { refresh: REFRESH, onSuccess: () => navigate(`/styles/${id}`, { replace: true }) });
  const client = useQueryClient();
  const discard = useAction(() => api.delete(`/style-profiles/${id}/versions/${version.number}/`).then(() => client.removeQueries({ queryKey: ["styles", id, "version", version.number] })), { done: "Draft discarded", refresh: REFRESH, onSuccess: () => navigate(`/styles/${id}`, { replace: true }) });
  const add = useAction(({ kind, value }: { kind: string; value: RuleValue }) => api.post(`/style-profiles/${id}/rules/`, { kind, value }), { done: "Rule added", refresh: REFRESH, onSuccess: () => setAdding(false) });

  const used = new Set(version.rules.map((rule) => rule.kind));
  const free = kinds.data?.filter((kind) => kind.key === "custom" || !used.has(kind.key)) ?? [];
  const groups = [...new Map((kinds.data ?? []).map((kind) => [kind.group, kind.group_label]))];
  const active = version.rules.filter((rule) => rule.is_enabled).length;
  return (
    <>
      {profile.can_edit && (
        <Card size="small">
          <div className="toolbar spread">
            <div>
              <Tag color={STATUS[version.status].color}>
                Version {version.number}: {STATUS[version.status].label.toLowerCase()}
              </Tag>
              <Typography.Text type="secondary">
                {draft ? "Check the rules. People write with them after you approve this version." : version.approved_by ? `Approved by ${version.approved_by}, ${dateTime(version.approved_at)}` : ""}
                {version.note && ` · ${version.note}`}
              </Typography.Text>
            </div>
            <div className="toolbar">
              {draft && (
                <>
                  <Button icon={<PlusOutlined />} onClick={() => setAdding(true)}>
                    Add a rule
                  </Button>
                  <Popconfirm title="Discard this draft?" description="Its rules and your changes to them are lost." onConfirm={() => discard.mutate()}>
                    <Button>Discard</Button>
                  </Popconfirm>
                </>
              )}
              {version.status === "approved" && <Button icon={<EditOutlined />} loading={start.isPending} onClick={() => start.mutate()}>{profile.draft ? "Open the draft" : "Change the rules"}</Button>}
              {version.status !== "approved" && (
                <Button type="primary" disabled={!active} onClick={() => setApproving(true)}>
                  {draft ? "Approve" : "Use this version again"}
                </Button>
              )}
            </div>
          </div>
        </Card>
      )}
      {profile.can_edit && profile.restricted > 0 && version.status !== "retired" && (
        <Alert
          type="warning"
          showIcon
          title={`${profile.restricted} of the documents can't be opened by everyone who will use this style`}
          description="The documents stay closed to them. Standard phrases and vocabulary come from the documents, so check that these rules give nothing away."
        />
      )}
      {version.notices.map((notice) => (
        <Alert key={notice} type="info" showIcon title={notice} />
      ))}
      <Figures version={version} />
      {!version.rules.length && <Typography.Text type="secondary">This version has no rules yet.</Typography.Text>}
      {groups.map(([group, label]) => {
        const rows = version.rules.filter((rule) => rule.group === group);
        return (
          rows.length > 0 && (
            <Card key={group} size="small" title={label}>
              <ul className="rules">
                {rows.map((rule) => (
                  <Rule key={rule.id} rule={rule} editable={draft && profile.can_edit} />
                ))}
              </ul>
            </Card>
          )
        );
      })}
      {adding && <RuleDialog kinds={free} saving={add.isPending} onSave={(kind, value) => add.mutate({ kind, value })} onClose={() => setAdding(false)} />}
      {approving && <ApproveDialog id={id} version={version} rules={active} onClose={() => setApproving(false)} />}
    </>
  );
}

function Figures({ version: { figures } }: { version: StyleVersion }) {
  const items = [
    figures.documents && `${number(figures.documents)} documents read`,
    figures.length && `${number(figures.length)} words in a document`,
    figures.sentence_length && `${number(figures.sentence_length, 1)} words in a sentence`,
    figures.paragraph_length && `${number(figures.paragraph_length, 1)} words in a paragraph`,
    figures.passive !== undefined && `${number(figures.passive)}% of sentences are passive`,
  ].filter(Boolean);
  return items.length ? <Typography.Text type="secondary">On average: {items.join(" · ")}</Typography.Text> : null;
}

function Rule({ rule, editable }: { rule: StyleRule; editable: boolean }) {
  const kinds = useRuleKinds();
  const [editing, setEditing] = useState(false);
  const change = useAction((body: { value?: RuleValue; is_enabled?: boolean }) => api.patch(`/style-rules/${rule.id}/`, body), { refresh: REFRESH, onSuccess: () => setEditing(false) });
  const remove = useAction(() => api.delete(`/style-rules/${rule.id}/`), { done: "Rule deleted", refresh: REFRESH });
  return (
    <li>
      <div style={{ flex: 1, minWidth: 0, opacity: rule.is_enabled ? 1 : 0.55 }}>
        <Typography.Text strong>{rule.label}</Typography.Text>
        {!rule.is_enabled && <Tag style={{ marginInlineStart: 8 }}>Off</Tag>}
        <div style={{ overflowWrap: "anywhere" }}>{rule.text}</div>
        {rule.origin === "person" ? (
          <Typography.Text type="secondary">Set by a person</Typography.Text>
        ) : rule.examples.length ? (
          <details>
            <summary>
              {rule.support} of {rule.measured} documents
            </summary>
            {rule.examples.map((example) => (
              <p key={`${example.document}-${example.position}`} style={{ margin: "4px 0" }}>
                “{example.text}” <Link to={placeLink(example.document, example.position, example.version)}>{example.title}</Link>
              </p>
            ))}
          </details>
        ) : (
          <Typography.Text type="secondary">
            {rule.support} of {rule.measured} documents
          </Typography.Text>
        )}
      </div>
      {editable && (
        <div className="toolbar">
          <Switch size="small" checked={rule.is_enabled} loading={change.isPending} onChange={(is_enabled) => change.mutate({ is_enabled })} aria-label={`Use the rule ${rule.label}`} />
          <Button size="small" onClick={() => setEditing(true)} aria-label={`Edit ${rule.label}`}>
            Edit
          </Button>
          {rule.origin === "person" && (
            <Popconfirm title="Delete this rule?" onConfirm={() => remove.mutate()}>
              <Button size="small" danger aria-label={`Delete ${rule.label}`}>
                Delete
              </Button>
            </Popconfirm>
          )}
        </div>
      )}
      {editing && <RuleDialog kinds={kinds.data ?? []} kind={rule.kind} value={rule.value} saving={change.isPending} onSave={(_, value) => change.mutate({ value })} onClose={() => setEditing(false)} />}
    </li>
  );
}

function ApproveDialog({ id, version, rules, onClose }: { id: number; version: StyleVersion; rules: number; onClose: () => void }) {
  const [note, setNote] = useState("");
  const navigate = useNavigate();
  const approve = useAction(() => api.post(`/style-profiles/${id}/versions/${version.number}/approve/`, { note }), {
    done: `Version ${version.number} is in use`,
    refresh: REFRESH,
    onSuccess: () => {
      onClose();
      navigate(`/styles/${id}`, { replace: true });
    },
  });
  return (
    <Modal open title={`Use version ${version.number}?`} okText="Approve" confirmLoading={approve.isPending} onOk={() => approve.mutate()} onCancel={onClose}>
      <div className="stack" style={{ gap: 8 }}>
        <Typography.Text>{`New texts follow its ${rules} ${rules === 1 ? "rule" : "rules"}. Earlier versions are kept, and you can go back to them.`}</Typography.Text>
        <Input value={note} maxLength={300} aria-label="Note" placeholder="Note, for example why it changed (optional)" onChange={(event) => setNote(event.target.value)} />
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------ documents

function Documents({ profile, version }: { profile: StyleProfileDetail; version?: StyleVersion }) {
  const { id } = profile;
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<number[]>([]);
  const [adding, setAdding] = useState(false);
  const documents = useStyleDocuments(id, page);
  const analyze = useAnalyze(id);
  const fromCategory = useAction(() => api.post(`/style-profiles/${id}/documents/from-category/`), { done: "Documents added", refresh: REFRESH });
  const take = useAction(() => api.post(`/style-profiles/${id}/documents/remove/`, { documents: selected }), {
    done: "Removed from this writing style",
    refresh: REFRESH,
    onSuccess: () => {
      setSelected([]);
      setPage(1);
    },
  });
  const busy = profile.analysis === "queued" || profile.analysis === "running";
  const weak = version?.sources.filter((item) => item.score !== null && item.score < 60) ?? [];
  return (
    <div className="stack">
      <div className="toolbar">
        <Button icon={<PlusOutlined />} onClick={() => setAdding(true)}>
          Add documents
        </Button>
        {profile.unassigned > 0 && (
          <Button loading={fromCategory.isPending} onClick={() => fromCategory.mutate()}>
            Add {profile.unassigned} more of {profile.category_name}
          </Button>
        )}
        <Button type="primary" disabled={busy || !profile.document_count} loading={analyze.isPending} onClick={() => analyze.mutate()}>
          {profile.approved || profile.draft ? "Analyze again" : "Analyze"}
        </Button>
        {selected.length > 0 && <Button onClick={() => take.mutate()}>Remove {selected.length}</Button>}
      </div>
      <Typography.Text type="secondary">An analysis writes its rules into a draft. Rules that a person set or turned off stay as they are.</Typography.Text>
      {weak.length > 0 && (
        <Alert
          type="info"
          showIcon
          title="These documents follow the rules least, and may belong to another style"
          description={weak.slice(0, 10).map((item) => (
            <div key={item.document}>
              <Link to={`/documents/${item.document}`}>{item.title}</Link> ({item.score}%)
            </div>
          ))}
        />
      )}
      <LoadError error={documents.error} retry={() => void documents.refetch()} />
      <DocumentTable rows={documents.data?.results} total={documents.data?.count} page={page} onPage={setPage} loading={documents.isPending} selected={selected} onSelect={setSelected} empty="No documents yet" />
      {adding && <AddDialog id={id} onClose={() => setAdding(false)} />}
    </div>
  );
}

function AddDialog({ id, onClose }: { id: number; onClose: () => void }) {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const documents = useDocuments({ status: "ready", page, search });
  const add = useAction(() => api.post(`/style-profiles/${id}/documents/`, { documents: selected }), { done: "Documents added", refresh: REFRESH, onSuccess: onClose });
  return (
    <Modal open width={1000} title="Add documents" okText={selected.length ? `Add ${selected.length}` : "Add"} okButtonProps={{ disabled: !selected.length }} confirmLoading={add.isPending} onOk={() => add.mutate()} onCancel={onClose}>
      <div className="stack">
        <Typography.Text type="secondary">Choose documents that are written as future ones should be. Private documents can't be used, because a style is for everyone.</Typography.Text>
        <SearchBox
          value={search}
          placeholder="Search the repository"
          onSearch={(value) => {
            setSearch(value.trim());
            setPage(1);
          }}
        />
        <LoadError error={documents.error} retry={() => void documents.refetch()} />
        <DocumentTable
          rows={documents.data?.results}
          total={documents.data?.count}
          page={page}
          onPage={setPage}
          loading={documents.isPending}
          selected={selected}
          onSelect={setSelected}
          canSelect={(row) => row.visibility !== "private"}
          empty="No documents"
        />
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------ versions

function Versions({ profile, onOpen }: { profile: StyleProfileDetail; onOpen: (version: number) => void }) {
  const query = useStyleVersions(profile.id);
  return (
    <>
      <LoadError error={query.error} retry={() => void query.refetch()} />
      <Table
        rowKey="number"
        size="middle"
        loading={query.isPending}
        dataSource={query.data}
        pagination={false}
        scroll={{ x: "max-content" }}
        columns={[
          { title: "Version", dataIndex: "number" },
          { title: "Status", key: "status", render: (_, row) => <Tag color={STATUS[row.status].color}>{STATUS[row.status].label}</Tag> },
          { title: "Rules", dataIndex: "rule_count", align: "right" },
          { title: "Note", dataIndex: "note" },
          { title: "Created", key: "created", render: (_, row) => `${dateTime(row.created_at)}, ${row.created_by}` },
          { title: "Approved", key: "approved", render: (_, row) => (row.approved_by ? `${dateTime(row.approved_at)}, ${row.approved_by}` : "–") },
          {
            title: "",
            key: "actions",
            render: (_, row) => (
              <div className="toolbar" style={{ flexWrap: "nowrap" }}>
                <Button size="small" onClick={() => onOpen(row.number)} aria-label={`Open version ${row.number}`}>
                  Open
                </Button>
                {profile.approved && row.number !== profile.approved && <Link to={`/styles/compare?a=${profile.id}:${profile.approved}&b=${profile.id}:${row.number}`}>Compare</Link>}
              </div>
            ),
          },
        ]}
      />
    </>
  );
}
