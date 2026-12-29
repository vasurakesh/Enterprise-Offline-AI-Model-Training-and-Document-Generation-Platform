import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Form, Input, Typography } from "antd";
import { api } from "../api/client";
import type { Me } from "../api/types";

export function LoginPage() {
  const client = useQueryClient();
  const login = useMutation({
    mutationFn: async (values: { username: string; password: string }) => {
      await api.get("/auth/csrf/");
      return api.post<Me>("/auth/login/", values);
    },
    onSuccess: (me) => client.setQueryData(["me"], me),
  });
  return (
    <main className="centered">
      <Card style={{ width: "100%", maxWidth: 380 }}>
        <Typography.Title level={3} style={{ marginTop: 0 }}>
          Offline AI Platform
        </Typography.Title>
        <Form layout="vertical" onFinish={login.mutate} requiredMark={false}>
          <Form.Item name="username" label="Username" rules={[{ required: true, message: "Enter your username" }]}>
            <Input autoComplete="username" autoFocus />
          </Form.Item>
          <Form.Item name="password" label="Password" rules={[{ required: true, message: "Enter your password" }]}>
            <Input.Password autoComplete="current-password" />
          </Form.Item>
          {login.error && <Alert type="error" showIcon title={login.error.message} style={{ marginBottom: 16 }} />}
          <Button type="primary" htmlType="submit" block loading={login.isPending}>
            Sign in
          </Button>
        </Form>
      </Card>
    </main>
  );
}
