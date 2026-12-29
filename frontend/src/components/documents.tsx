import { Button, Empty, Form, Input, Progress, Select, Table, Tag, Tooltip, Typography, type TableProps } from "antd";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { useDocumentOptions } from "../api/hooks";
import type { DocumentRow, VersionSummary, Visibility } from "../api/types";
import { ago, bytes } from "../format";

export const VISIBILITY: Record<Visibility, { label: string; note: string }> = {
  private: { label: "Only me", note: "Document administrators can also open it" },
  department: { label: "Department", note: "Everyone in the department" },
  organization: { label: "Whole organization", note: "Every user of the platform" },
};

export function DocumentStatusTag({ version }: { version: VersionSummary | null }) {
  if (!version) return null;
  if (version.status === "queued") return <Tag>Waiting</Tag>;
  if (version.status === "ready") return <Tag color="success">Ready</Tag>;
  if (version.status === "failed")
    return (
      <Tooltip title={version.error}>
        <Tag color="error">Failed</Tag>
      </Tooltip>
    );
  return (
    <div style={{ minWidth: 150 }}>
      <Progress percent={version.progress} size="small" aria-label={`Processing ${version.filename}`} />
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {version.step}
      </Typography.Text>
    </div>
  );
}

const UNIT = { page: ["page", "pages"], slide: ["slide", "slides"], sheet: ["sheet", "sheets"], "": ["", ""] } as const;

export const pageText = (version: Pick<VersionSummary, "page_count" | "page_kind">) =>
  version.page_count ? `${version.page_count} ${UNIT[version.page_kind][version.page_count === 1 ? 0 : 1]}` : "";

/** Documents with paging. Pages add filters around it and actions through `selection`. */
export function DocumentTable(props: {
  rows?: DocumentRow[];
  total?: number;
  page: number;
  onPage: (page: number) => void;
  loading: boolean;
  selected?: number[];
  onSelect?: (ids: number[]) => void;
  canSelect?: (row: DocumentRow) => boolean;
  empty: React.ReactNode;
}) {
  const columns: TableProps<DocumentRow>["columns"] = [
    {
      title: "Document",
      key: "title",
      width: "40%",
      render: (_, row) => (
        <div style={{ minWidth: 220, overflowWrap: "anywhere" }}>
          <Link to={`/documents/${row.id}`}>{row.title}</Link>
          <br />
          <Typography.Text type="secondary">
            {[row.latest?.format_label, row.latest && pageText(row.latest), bytes(row.latest?.size_bytes), row.reference].filter(Boolean).join(" · ")}
          </Typography.Text>
          {row.tags.length > 0 && (
            <div style={{ marginTop: 4 }}>
              {row.tags.map((tag) => (
                <Tag key={tag}>{tag}</Tag>
              ))}
            </div>
          )}
        </div>
      ),
    },
    {
      title: "Category",
      key: "category",
      render: (_, row) => row.category_name ?? <Typography.Text type="secondary">Not categorized</Typography.Text>,
    },
    {
      title: "Who can see it",
      key: "visibility",
      render: (_, row) =>
        row.visibility === "department" ? row.department_name : row.visibility === "private" ? "Only the owner" : VISIBILITY.organization.label,
    },
    { title: "Status", key: "status", render: (_, row) => <DocumentStatusTag version={row.latest} /> },
    {
      title: "Uploaded",
      key: "created",
      render: (_, row) => (
        <span style={{ whiteSpace: "nowrap" }}>
          {ago(row.created_at)}
          <br />
          <Typography.Text type="secondary">{row.owner}</Typography.Text>
        </span>
      ),
    },
  ];
  return (
    <Table<DocumentRow>
      size="middle"
      rowKey="id"
      loading={props.loading}
      dataSource={props.rows}
      columns={columns}
      scroll={{ x: "max-content" }}
      pagination={{ current: props.page, pageSize: 25, total: props.total, onChange: props.onPage, showSizeChanger: false, hideOnSinglePage: true }}
      locale={{ emptyText: <Empty description={props.empty} /> }}
      rowSelection={
        props.onSelect && {
          selectedRowKeys: props.selected,
          preserveSelectedRowKeys: true,
          onChange: (keys) => props.onSelect!(keys as number[]),
          getCheckboxProps: (row) => ({
            disabled: props.canSelect ? !props.canSelect(row) : false,
            "aria-label": `Select ${row.title}`,
          }),
        }
      }
    />
  );
}

/** Visibility, department and sharing. Offers only what this user may choose. */
export function PlacementFields({ allowPrivate = true, needsDepartment = false }: { allowPrivate?: boolean; needsDepartment?: boolean }) {
  const { data: options } = useDocumentOptions();
  const visibility = Form.useWatch("visibility") as Visibility | undefined;
  if (!options) return null;
  const own = options.departments.filter((item) => options.own_departments.includes(item.id));
  const choices = options.visibilities.filter((value) => allowPrivate || value !== "private");
  return (
    <>
      <Form.Item
        name="visibility"
        label="Who can see it"
        rules={[{ required: true, message: "Choose who can see it" }]}
        extra={visibility && VISIBILITY[visibility].note}
      >
        <Select options={choices.map((value) => ({ value, label: VISIBILITY[value].label }))} />
      </Form.Item>
      {(visibility !== "private" || !allowPrivate) && own.length > 0 && (
        <Form.Item
          name="department"
          label={visibility === "department" || needsDepartment ? "Department" : "Responsible department"}
          rules={[{ required: visibility === "department" || needsDepartment, message: "Choose a department" }]}
        >
          <Select allowClear options={own.map(({ id, name }) => ({ value: id, label: name }))} />
        </Form.Item>
      )}
      {visibility === "department" && options.can_share && options.departments.length > 1 && (
        <Form.Item name="shared_departments" label="Also share with">
          <Select
            mode="multiple"
            optionFilterProp="label"
            placeholder="No other department"
            options={options.departments.map(({ id, name }) => ({ value: id, label: name }))}
          />
        </Form.Item>
      )}
    </>
  );
}

/** The form leaves out hidden fields, so the ones that no longer apply are cleared here. */
export function placementValues(values: { visibility: Visibility; department?: number; shared_departments?: number[] }) {
  return {
    visibility: values.visibility,
    department: values.department ?? null,
    shared_departments: values.visibility === "department" ? (values.shared_departments ?? []) : [],
  };
}

export const TagsInput = (props: { value?: string[]; onChange?: (value: string[]) => void; id?: string }) => (
  <Select {...props} mode="tags" open={false} suffixIcon={null} tokenSeparators={[","]} placeholder="Type a tag and press Enter" />
);

export function SearchBox(props: { value: string; onSearch: (value: string) => void; placeholder: string }) {
  const [text, setText] = useState(props.value);
  useEffect(() => setText(props.value), [props.value]);
  return (
    <Input.Search
      value={text}
      onChange={(event) => setText(event.target.value)}
      allowClear
      onSearch={props.onSearch}
      placeholder={props.placeholder}
      aria-label={props.placeholder}
      style={{ maxWidth: 300 }}
    />
  );
}

export const LinkButton = ({ to, children, ...rest }: { to: string; children: React.ReactNode; type?: "primary"; icon?: React.ReactNode }) => (
  <Link to={to}>
    <Button {...rest} tabIndex={-1}>
      {children}
    </Button>
  </Link>
);
