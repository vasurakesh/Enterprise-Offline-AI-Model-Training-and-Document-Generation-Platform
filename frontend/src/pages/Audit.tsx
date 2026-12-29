import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Input, Select, Table, Typography } from "antd";
import { useState } from "react";
import { api } from "../api/client";
import type { AuditEntry, Page } from "../api/types";
import { LoadError, PageHeader } from "../components/common";
import { actionText, dateTime } from "../format";

export function AuditPage() {
  const [page, setPage] = useState(1);
  const [action, setAction] = useState("");
  const [actor, setActor] = useState("");
  const query = useQuery({
    queryKey: ["audit", page, action, actor],
    queryFn: () => api.get<Page<AuditEntry>>(`/audit-log/?${new URLSearchParams({ page: String(page), action, actor })}`),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="stack">
      <PageHeader title="Audit log" note="Entries can't be edited or deleted here" />
      <div className="toolbar">
        <Select
          value={action}
          aria-label="Type of action"
          style={{ width: 180 }}
          onChange={(value) => {
            setPage(1);
            setAction(value);
          }}
          options={[
            { value: "", label: "All actions" },
            { value: "auth.", label: "Sign-in" },
            { value: "auth.login_failed", label: "Failed sign-ins" },
            { value: "user.", label: "Users" },
            { value: "department.", label: "Departments" },
            { value: "model.", label: "Models" },
          ]}
        />
        <Input.Search
          placeholder="Username"
          allowClear
          style={{ maxWidth: 220 }}
          onSearch={(value) => {
            setPage(1);
            setActor(value);
          }}
        />
      </div>
      <LoadError error={query.error} retry={() => void query.refetch()} />
      <Table
        size="small"
        rowKey="id"
        loading={query.isFetching && !query.data}
        dataSource={query.data?.results}
        scroll={{ x: true }}
        pagination={{ current: page, pageSize: 25, total: query.data?.count, onChange: setPage, showSizeChanger: false }}
        expandable={{
          rowExpandable: (row) => Object.keys(row.metadata).length > 0,
          expandedRowRender: (row) => (
            <Typography.Text code style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
              {JSON.stringify(row.metadata, null, 2)}
            </Typography.Text>
          ),
        }}
        columns={[
          { title: "Time", dataIndex: "created_at", render: dateTime },
          { title: "User", dataIndex: "actor_name", render: (v) => v ?? "–" },
          { title: "Action", dataIndex: "action", render: (value: string, row) => `${actionText(value)} ${row.target_label}` },
          { title: "Address", dataIndex: "ip_address", render: (v) => v ?? "–" },
        ]}
      />
    </div>
  );
}
