import { CheckCircleFilled, CloseCircleFilled, ExclamationCircleFilled } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, App, Button, Card, Skeleton, Statistic, Table, Tag, Typography } from "antd";
import { Link } from "react-router";
import { ApiError, api } from "../api/client";
import { useAction, useCan } from "../api/hooks";
import type { HealthReport, IndexNumbers } from "../api/types";
import { LoadError, PageHeader } from "../components/common";
import { number } from "../format";

interface IndexReport extends IndexNumbers {
  problems: { document: number; title: string; error: string }[];
}

const STATE = {
  ok: <Tag color="success" icon={<CheckCircleFilled />}>Working</Tag>,
  warning: <Tag color="warning" icon={<ExclamationCircleFilled />}>Check</Tag>,
  failed: <Tag color="error" icon={<CloseCircleFilled />}>Failed</Tag>,
};

async function load(): Promise<HealthReport> {
  try {
    return await api.get<HealthReport>("/health/");
  } catch (error) {
    // An unhealthy platform answers 503, with the same report in the body.
    if (error instanceof ApiError && error.status === 503 && error.body) return error.body as HealthReport;
    throw error;
  }
}

export function HealthPage() {
  const can = useCan();
  const query = useQuery({ queryKey: ["health"], queryFn: load, refetchInterval: 30_000 });
  return (
    <div className="stack">
      <PageHeader
        title="System health"
        actions={
          <Button loading={query.isFetching} onClick={() => void query.refetch()}>
            Check again
          </Button>
        }
      />
      <LoadError error={query.error} retry={() => void query.refetch()} />
      {query.data && (
        <Alert
          showIcon
          type={query.data.healthy ? "success" : "error"}
          title={query.data.healthy ? "Every required service works." : "A required service has failed."}
        />
      )}
      <Table
        rowKey="key"
        loading={query.isPending}
        dataSource={query.data?.checks}
        pagination={false}
        scroll={{ x: true }}
        columns={[
          { title: "Service", dataIndex: "label" },
          { title: "State", dataIndex: "state", render: (state: keyof typeof STATE) => STATE[state] },
          { title: "Detail", dataIndex: "detail" },
          { title: "Time", dataIndex: "ms", align: "right", render: (v) => `${v} ms` },
        ]}
      />
      {can("documents.manage_all") && <SearchIndex />}
    </div>
  );
}

function SearchIndex() {
  const { modal } = App.useApp();
  const query = useQuery({ queryKey: ["search-index"], queryFn: () => api.get<IndexReport>("/search-index/"), refetchInterval: 30_000 });
  const rebuild = useAction(() => api.post("/search-index/"), { done: "The index is being built again", refresh: ["search-index", "dashboard"] });
  const data = query.data;
  return (
    <Card
      size="small"
      title="Search index"
      extra={
        <Button
          size="small"
          loading={rebuild.isPending}
          onClick={() =>
            modal.confirm({
              title: "Build the search index again?",
              content: "Nothing is lost: the index is made from the stored documents. Until it is done, search and chat find less.",
              okText: "Build again",
              onOk: () => rebuild.mutateAsync().catch(() => undefined),
            })
          }
        >
          Build again
        </Button>
      }
    >
      <LoadError error={query.error} retry={() => void query.refetch()} />
      {query.isPending && <Skeleton active />}
      {data && (
        <div className="stack">
          <div className="tiles">
            <Statistic title="Documents indexed" value={number(data.indexed)} />
            <Statistic title="Waiting" value={number(data.waiting)} />
            <Statistic title="Failed" value={number(data.failed)} />
            <Statistic title="Passages" value={number(data.passages)} />
            <Statistic title="Vectors" value={number(data.vectors)} />
          </div>
          {data.embedding_model && (
            <Typography.Text type="secondary">
              Embedding model {data.embedding_model} ({data.dimensions} dimensions), reranking model {data.reranker}
            </Typography.Text>
          )}
          {data.problems.map((item) => (
            <Alert key={item.document} type="warning" showIcon title={<Link to={`/documents/${item.document}`}>{item.title}</Link>} description={item.error} />
          ))}
        </div>
      )}
    </Card>
  );
}
