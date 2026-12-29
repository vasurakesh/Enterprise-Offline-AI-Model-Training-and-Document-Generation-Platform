import { useQuery } from "@tanstack/react-query";
import { App, Button, Card, Form, Input, Modal, Popconfirm, Select, Switch, Table, Tabs, Tag, Typography } from "antd";
import { useState } from "react";
import { ApiError, api } from "../api/client";
import { useAction } from "../api/hooks";
import type { Department, Page, Role, User } from "../api/types";
import { LoadError, PageHeader } from "../components/common";
import { dateTime } from "../format";

const useRoles = () => useQuery({ queryKey: ["roles"], queryFn: () => api.get<Role[]>("/roles/"), staleTime: Infinity });
const useDepartments = () => useQuery({ queryKey: ["departments"], queryFn: () => api.get<Department[]>("/departments/") });

export function UsersPage() {
  return (
    <div className="stack">
      <PageHeader title="Users" />
      <Tabs
        items={[
          { key: "users", label: "Users", children: <Users /> },
          { key: "departments", label: "Departments", children: <Departments /> },
          { key: "roles", label: "Roles", children: <Roles /> },
        ]}
      />
    </div>
  );
}

function Users() {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<User | "new" | null>(null);
  const [resetting, setResetting] = useState<User | null>(null);
  const query = useQuery({
    queryKey: ["users", page, search],
    queryFn: () => api.get<Page<User>>(`/users/?page=${page}&search=${encodeURIComponent(search)}`),
  });
  return (
    <div className="stack">
      <div className="toolbar spread">
        <Input.Search
          placeholder="Search by username"
          allowClear
          style={{ maxWidth: 260 }}
          onSearch={(value) => {
            setPage(1);
            setSearch(value);
          }}
        />
        <Button type="primary" onClick={() => setEditing("new")}>
          Add user
        </Button>
      </div>
      <LoadError error={query.error} retry={() => void query.refetch()} />
      <Table
        rowKey="id"
        loading={query.isPending}
        dataSource={query.data?.results}
        scroll={{ x: true }}
        pagination={{ current: page, pageSize: 25, total: query.data?.count, onChange: setPage, hideOnSinglePage: true }}
        columns={[
          {
            title: "User",
            dataIndex: "username",
            render: (_, row) => (
              <>
                {row.username} {!row.is_active && <Tag>Deactivated</Tag>}
                {row.must_change_password && row.is_active && <Tag color="warning">Temporary password</Tag>}
                <br />
                <Typography.Text type="secondary">{[row.first_name, row.last_name].filter(Boolean).join(" ")}</Typography.Text>
              </>
            ),
          },
          { title: "Role", dataIndex: "role_name" },
          { title: "Department", dataIndex: "department_name", render: (v) => v ?? "–" },
          { title: "Last sign-in", dataIndex: "last_login", render: (v) => (v ? dateTime(v) : "Never") },
          {
            title: "",
            key: "actions",
            render: (_, row) => (
              <div className="toolbar" style={{ flexWrap: "nowrap" }}>
                <Button size="small" onClick={() => setEditing(row)}>
                  Edit
                </Button>
                <Button size="small" onClick={() => setResetting(row)}>
                  Reset password
                </Button>
              </div>
            ),
          },
        ]}
      />
      {editing && <UserDialog user={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      {resetting && <ResetDialog user={resetting} onClose={() => setResetting(null)} />}
    </div>
  );
}

/** Submits a dialog's form and puts the server's field errors next to the fields. */
function useDialogForm<V extends object>(send: (values: V) => Promise<unknown>, done: string, refresh: string[], onClose: () => void) {
  const [form] = Form.useForm<V>();
  const { message } = App.useApp();
  const action = useAction(send, { done, refresh, onSuccess: onClose });
  const { mutateAsync, isPending } = action;
  const submit = async (values: V) => {
    try {
      await mutateAsync(values);
    } catch (error) {
      if (error instanceof ApiError && Object.keys(error.fields).length) {
        message.destroy();
        form.setFields(Object.entries(error.fields).map(([name, errors]) => ({ name, errors })) as Parameters<typeof form.setFields>[0]);
      }
    }
  };
  return { form, submit, isPending };
}

function UserDialog({ user, onClose }: { user: User | null; onClose: () => void }) {
  const roles = useRoles();
  const departments = useDepartments();
  const { form, submit, isPending } = useDialogForm<Partial<User>>(
    (values) => {
      const body = { ...values, department: values.department ?? null };
      return user ? api.patch(`/users/${user.id}/`, body) : api.post("/users/", body);
    },
    user ? "User saved" : "User created",
    ["users", "departments", "me"],
    onClose,
  );
  return (
    <Modal open title={user ? `Edit ${user.username}` : "Add user"} okText={user ? "Save" : "Add user"} onOk={form.submit} confirmLoading={isPending} onCancel={onClose}>
      <Form form={form} layout="vertical" onFinish={submit} initialValues={user ?? { role: "user", is_active: true }}>
        <Form.Item name="username" label="Username" rules={[{ required: true, message: "Enter a username" }]}>
          <Input autoComplete="off" />
        </Form.Item>
        {!user && (
          <Form.Item name="password" label="Temporary password" extra="At least 12 characters. The user must replace it at first sign-in" rules={[{ required: true, min: 12 }]}>
            <Input.Password autoComplete="new-password" />
          </Form.Item>
        )}
        <div className="halves" style={{ rowGap: 0 }}>
          <Form.Item name="first_name" label="First name">
            <Input />
          </Form.Item>
          <Form.Item name="last_name" label="Last name">
            <Input />
          </Form.Item>
        </div>
        <Form.Item name="email" label="Email" rules={[{ type: "email" }]}>
          <Input />
        </Form.Item>
        <Form.Item name="role" label="Role" rules={[{ required: true }]}>
          <Select options={roles.data?.map((role) => ({ value: role.slug, label: role.name }))} />
        </Form.Item>
        <Form.Item name="department" label="Department">
          <Select allowClear placeholder="None" options={departments.data?.map((item) => ({ value: item.id, label: item.name }))} />
        </Form.Item>
        {user && (
          <Form.Item name="is_active" label="Can sign in" valuePropName="checked">
            <Switch />
          </Form.Item>
        )}
      </Form>
    </Modal>
  );
}

function ResetDialog({ user, onClose }: { user: User; onClose: () => void }) {
  const { form, submit, isPending } = useDialogForm<{ password: string }>(
    (values) => api.post(`/users/${user.id}/reset-password/`, values),
    "Password reset",
    ["users"],
    onClose,
  );
  return (
    <Modal open title={`Reset the password of ${user.username}`} okText="Reset password" onOk={form.submit} confirmLoading={isPending} onCancel={onClose}>
      <Typography.Paragraph>This signs {user.username} out everywhere. They must replace the temporary password at the next sign-in.</Typography.Paragraph>
      <Form form={form} layout="vertical" onFinish={submit}>
        <Form.Item name="password" label="Temporary password" extra="At least 12 characters" rules={[{ required: true, min: 12 }]}>
          <Input.Password autoComplete="new-password" />
        </Form.Item>
      </Form>
    </Modal>
  );
}

function Departments() {
  const query = useDepartments();
  const [editing, setEditing] = useState<Department | "new" | null>(null);
  const remove = useAction((id: number) => api.delete(`/departments/${id}/`), { done: "Department deleted", refresh: ["departments"] });
  return (
    <div className="stack">
      <div className="toolbar spread">
        <Typography.Text type="secondary">Document access by department starts in phase 2.</Typography.Text>
        <Button type="primary" onClick={() => setEditing("new")}>
          Add department
        </Button>
      </div>
      <LoadError error={query.error} retry={() => void query.refetch()} />
      <Table
        rowKey="id"
        loading={query.isPending}
        dataSource={query.data}
        scroll={{ x: true }}
        columns={[
          { title: "Name", dataIndex: "name" },
          { title: "Code", dataIndex: "code" },
          { title: "Description", dataIndex: "description", render: (v) => v || "–" },
          { title: "Users", dataIndex: "user_count", align: "right" },
          {
            title: "",
            key: "actions",
            render: (_, row) => (
              <div className="toolbar" style={{ flexWrap: "nowrap" }}>
                <Button size="small" onClick={() => setEditing(row)}>
                  Edit
                </Button>
                <Popconfirm title={`Delete ${row.name}?`} onConfirm={() => remove.mutate(row.id)}>
                  <Button size="small" danger disabled={row.user_count > 0}>
                    Delete
                  </Button>
                </Popconfirm>
              </div>
            ),
          },
        ]}
      />
      {editing && <DepartmentDialog department={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
    </div>
  );
}

function DepartmentDialog({ department, onClose }: { department: Department | null; onClose: () => void }) {
  const { form, submit, isPending } = useDialogForm<Partial<Department>>(
    (values) => (department ? api.patch(`/departments/${department.id}/`, values) : api.post("/departments/", values)),
    "Department saved",
    ["departments", "users"],
    onClose,
  );
  return (
    <Modal open title={department ? `Edit ${department.name}` : "Add department"} okText="Save" onOk={form.submit} confirmLoading={isPending} onCancel={onClose}>
      <Form form={form} layout="vertical" onFinish={submit} initialValues={department ?? {}}>
        <Form.Item name="name" label="Name" rules={[{ required: true, message: "Enter a name" }]}>
          <Input />
        </Form.Item>
        <Form.Item
          name="code"
          label="Code"
          extra="Short identifier, for example finance"
          rules={[{ required: true, pattern: /^[\w-]+$/, message: "Use letters, digits, dashes and underscores" }]}
        >
          <Input />
        </Form.Item>
        <Form.Item name="description" label="Description">
          <Input />
        </Form.Item>
      </Form>
    </Modal>
  );
}

function Roles() {
  const query = useRoles();
  return (
    <div className="halves">
      <LoadError error={query.error} retry={() => void query.refetch()} />
      {query.data?.map((role) => (
        <Card key={role.slug} size="small" title={role.name}>
          <Typography.Paragraph>{role.description}</Typography.Paragraph>
          {role.permissions.map((code) => (
            <Tag key={code} style={{ marginBottom: 4 }}>
              {code}
            </Tag>
          ))}
        </Card>
      ))}
    </div>
  );
}
