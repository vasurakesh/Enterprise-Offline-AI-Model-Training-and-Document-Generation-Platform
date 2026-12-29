import { useQueryClient } from "@tanstack/react-query";
import { App, Button, Card, Form, Input, Typography } from "antd";
import { useState } from "react";
import { ApiError, api } from "../api/client";
import type { Me } from "../api/types";

interface Values {
  current_password: string;
  new_password: string;
  repeat: string;
}

export function PasswordPage({ forced = false }: { forced?: boolean }) {
  const [form] = Form.useForm<Values>();
  const [saving, setSaving] = useState(false);
  const client = useQueryClient();
  const { message } = App.useApp();

  async function save({ current_password, new_password }: Values) {
    setSaving(true);
    try {
      const me = await api.post<Me>("/auth/change-password/", { current_password, new_password });
      form.resetFields();
      message.success("Password changed");
      client.setQueryData(["me"], me);
    } catch (error) {
      const fields = error instanceof ApiError ? error.fields : {};
      if (Object.keys(fields).length)
        form.setFields(Object.entries(fields).map(([name, errors]) => ({ name: name as keyof Values, errors })));
      else message.error((error as Error).message);
    } finally {
      setSaving(false);
    }
  }

  const card = (
    <Card style={{ width: "100%", maxWidth: 420 }}>
      <Typography.Title level={3} style={{ marginTop: 0 }}>
        {forced ? "Choose your own password" : "Change password"}
      </Typography.Title>
      {forced && <Typography.Paragraph>Your current password is temporary. Replace it to continue.</Typography.Paragraph>}
      <Form form={form} layout="vertical" onFinish={save} requiredMark={false}>
        <Form.Item name="current_password" label="Current password" rules={[{ required: true }]}>
          <Input.Password autoComplete="current-password" />
        </Form.Item>
        <Form.Item name="new_password" label="New password" extra="At least 12 characters" rules={[{ required: true, min: 12 }]}>
          <Input.Password autoComplete="new-password" />
        </Form.Item>
        <Form.Item
          name="repeat"
          label="Repeat the new password"
          dependencies={["new_password"]}
          rules={[
            { required: true },
            ({ getFieldValue }) => ({
              validator: (_, value) =>
                !value || value === getFieldValue("new_password")
                  ? Promise.resolve()
                  : Promise.reject(new Error("The passwords don't match")),
            }),
          ]}
        >
          <Input.Password autoComplete="new-password" />
        </Form.Item>
        <Button type="primary" htmlType="submit" loading={saving} block>
          Change password
        </Button>
      </Form>
    </Card>
  );
  return forced ? <main className="centered">{card}</main> : card;
}
