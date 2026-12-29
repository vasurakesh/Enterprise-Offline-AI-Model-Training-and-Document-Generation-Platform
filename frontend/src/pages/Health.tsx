import { CheckCircleFilled, CloseCircleFilled, ExclamationCircleFilled } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Table, Tag } from "antd";
import { ApiError, api } from "../api/client";
import type { HealthReport } from "../api/types";
import { LoadError, PageHeader } from "../components/common";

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
    </div>
  );
}
