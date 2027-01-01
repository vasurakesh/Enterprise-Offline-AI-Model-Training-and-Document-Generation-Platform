import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Card, Empty, Result, Segmented, Skeleton, Table, Typography } from "antd";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError, api } from "../api/client";
import { placeLink, type Entity, type EntityDetail } from "../api/retrieval";
import type { Page } from "../api/types";
import { LoadError, PageHeader } from "../components/common";
import { EntityTag, Quote } from "../components/connections";
import { SearchBox } from "../components/documents";
import { documentCount } from "./KnowledgeBases";

const KIND = { name: "Name", term: "Abbreviation" };

export function ConnectionsPage() {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("");
  const query = useQuery({
    queryKey: ["connections", "entities", page, search, kind],
    queryFn: () =>
      api.get<Page<Entity>>(`/entities/?page=${page}&search=${encodeURIComponent(search)}${kind && `&kind=${kind}`}${search ? "&min_documents=1" : ""}`),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="stack">
      <PageHeader title="Names and terms" note="Projects, places, bodies and abbreviations that connect the documents you can open" />
      <div className="toolbar">
        <SearchBox
          value={search}
          placeholder="Search names and terms"
          onSearch={(value) => {
            setSearch(value.trim());
            setPage(1);
          }}
        />
        <Segmented
          value={kind}
          onChange={(value) => {
            setKind(value);
            setPage(1);
          }}
          options={[
            { value: "", label: "All" },
            { value: "name", label: "Names" },
            { value: "term", label: "Abbreviations" },
          ]}
        />
      </div>
      <LoadError error={query.error} retry={() => void query.refetch()} />
      <Table<Entity>
        rowKey="id"
        loading={query.isPending}
        dataSource={query.data?.results}
        scroll={{ x: true }}
        pagination={{ current: page, pageSize: 25, total: query.data?.count, onChange: setPage, showSizeChanger: false, hideOnSinglePage: true }}
        locale={{ emptyText: <Empty description={search ? "Nothing found" : "Nothing connects two documents yet"} /> }}
        columns={[
          { title: "Name or term", dataIndex: "label", render: (label, row) => <Link to={`/connections/${row.id}`}>{label}</Link> },
          { title: "Meaning", dataIndex: "meaning" },
          { title: "Type", dataIndex: "kind", render: (value: Entity["kind"]) => KIND[value] },
          { title: "Found in", dataIndex: "document_count", render: documentCount },
        ]}
      />
    </div>
  );
}

export function EntityPage() {
  const id = Number(useParams().id);
  const query = useQuery({ queryKey: ["connections", "entity", id], queryFn: () => api.get<EntityDetail>(`/entities/${id}/mentions/`) });
  if (query.error instanceof ApiError && query.error.status === 404)
    return <Result status="404" title="This name is in no document you can open" extra={<Link to="/connections">All names and terms</Link>} />;
  if (query.error) return <LoadError error={query.error} retry={() => void query.refetch()} />;
  if (!query.data) return <Skeleton active />;
  const { label, meaning, kind, documents, together } = query.data;
  return (
    <div className="stack">
      <PageHeader title={label} note={[KIND[kind], meaning, `in ${documentCount(documents.length)}`].filter(Boolean).join(" · ")} />
      <div className="split">
        <div className="stack">
          {documents.map((document) => (
            <Card key={document.id} size="small" title={<Link to={`/documents/${document.id}`}>{document.title}</Link>}>
              <div className="stack" style={{ gap: 8 }}>
                {document.examples.map((example) => (
                  <Quote key={example.position} text={example.text} page={example.page} to={placeLink(document.id, example.position)} />
                ))}
                {document.passages > document.examples.length && (
                  <Typography.Text type="secondary">and in {document.passages - document.examples.length} more passages</Typography.Text>
                )}
              </div>
            </Card>
          ))}
        </div>
        <Card size="small" title="Mentioned together with" style={{ alignSelf: "start" }}>
          {together.length === 0 && <Typography.Text type="secondary">No other name or term</Typography.Text>}
          <div className="toolbar">
            {together.map((entity) => (
              <EntityTag key={entity.id} entity={entity} />
            ))}
          </div>
        </Card>
      </div>
    </div>
  );
}
