import { MessageOutlined, PlusOutlined, UploadOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { App, Button, Modal, Result, Skeleton, Typography } from "antd";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ApiError, api } from "../api/client";
import { useAction, useCan, useDocuments } from "../api/hooks";
import type { KnowledgeBase } from "../api/types";
import { LoadError, PageHeader } from "../components/common";
import { DocumentTable, SearchBox } from "../components/documents";
import { KIND, KnowledgeBaseDialog, audience, documentCount } from "./KnowledgeBases";

const REFRESH = ["knowledge-bases", "documents", "document"];

export function KnowledgeBasePage() {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const can = useCan();
  const { modal } = App.useApp();
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const [dialog, setDialog] = useState<"edit" | "add" | null>(null);
  const base = useQuery({ queryKey: ["knowledge-bases", id], queryFn: () => api.get<KnowledgeBase>(`/knowledge-bases/${id}/`) });
  const documents = useDocuments({ knowledge_base: id, page, search });
  const take = useAction((ids: number[]) => api.post(`/knowledge-bases/${id}/remove/`, { documents: ids }), {
    done: "Removed from this knowledge base",
    refresh: REFRESH,
    onSuccess: () => {
      setSelected([]);
      setPage(1);
    },
  });
  const remove = useAction(() => api.delete(`/knowledge-bases/${id}/`), {
    done: "Knowledge base deleted",
    refresh: ["knowledge-bases", "documents", "document", "document-options"],
    onSuccess: () => navigate("/knowledge-bases"),
  });

  if (base.error instanceof ApiError && base.error.status === 404)
    return <Result status="404" title="This knowledge base does not exist, or you don't have access to it" extra={<Link to="/knowledge-bases">All knowledge bases</Link>} />;
  if (base.error) return <LoadError error={base.error} retry={() => void base.refetch()} />;
  if (!base.data) return <Skeleton active />;
  const { name, description, kind, can_edit, document_count, ready_count, searchable_count } = base.data;
  const unread = document_count - ready_count;
  const preparing = ready_count - searchable_count;

  return (
    <div className="stack">
      <PageHeader
        title={name}
        note={`${KIND[kind]} · ${audience(base.data)} · ${documentCount(document_count)}${unread ? `, ${unread} not read yet` : ""}${preparing > 0 ? `, ${preparing} not searchable yet` : ""}`}
        actions={
          <>
            {can("models.use") && searchable_count > 0 && (
              <Button icon={<MessageOutlined />} onClick={() => navigate(`/chat?knowledge_base=${id}`)}>
                Ask about these documents
              </Button>
            )}
          {can_edit && (
            <>
              <Button type="primary" icon={<PlusOutlined />} onClick={() => setDialog("add")}>
                Add documents
              </Button>
              <Button icon={<UploadOutlined />} onClick={() => navigate(`/documents/upload?knowledge_base=${id}`)}>
                Upload new
              </Button>
              <Button onClick={() => setDialog("edit")}>Edit</Button>
              <Button
                danger
                onClick={() =>
                  modal.confirm({
                    title: `Delete “${name}”?`,
                    content: "The documents in it stay in the repository.",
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
      {description && <Typography.Paragraph style={{ margin: 0 }}>{description}</Typography.Paragraph>}
      <LoadError error={documents.error} retry={() => void documents.refetch()} />
      <div className="toolbar">
        <SearchBox
          value={search}
          placeholder="Search in this knowledge base"
          onSearch={(value) => {
            setSearch(value.trim());
            setPage(1);
          }}
        />
        {selected.length > 0 && <Button onClick={() => take.mutate(selected)}>Remove {selected.length} from this knowledge base</Button>}
      </div>
      <DocumentTable
        rows={documents.data?.results}
        total={documents.data?.count}
        page={page}
        onPage={setPage}
        loading={documents.isPending}
        selected={selected}
        onSelect={can_edit ? setSelected : undefined}
        empty={search ? "No document matches" : "No documents here yet"}
      />
      {dialog === "edit" && <KnowledgeBaseDialog base={base.data} onClose={() => setDialog(null)} onSaved={() => setDialog(null)} />}
      {dialog === "add" && <AddDialog id={id} onClose={() => setDialog(null)} />}
    </div>
  );
}

function AddDialog({ id, onClose }: { id: number; onClose: () => void }) {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const documents = useDocuments({ not_in_knowledge_base: id, page, search });
  const add = useAction(() => api.post(`/knowledge-bases/${id}/add/`, { documents: selected }), {
    done: "Added to this knowledge base",
    refresh: REFRESH,
    onSuccess: onClose,
  });
  return (
    <Modal
      open
      width={1000}
      title="Add documents"
      okText={selected.length ? `Add ${selected.length}` : "Add"}
      okButtonProps={{ disabled: !selected.length }}
      confirmLoading={add.isPending}
      onOk={() => add.mutate()}
      onCancel={onClose}
    >
      <div className="stack">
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
          empty="No other documents"
        />
      </div>
    </Modal>
  );
}
