import { Button, Result, Spin } from "antd";
import { Navigate, Route, Routes } from "react-router";
import { ApiError } from "./api/client";
import { useCan, useMe } from "./api/hooks";
import type { Capability } from "./api/types";
import { Shell } from "./components/Shell";
import { AuditPage } from "./pages/Audit";
import { ComparePage } from "./pages/Compare";
import { DashboardPage } from "./pages/Dashboard";
import { HealthPage } from "./pages/Health";
import { ImportPage } from "./pages/Import";
import { LoginPage } from "./pages/Login";
import { ModelPage } from "./pages/Model";
import { ModelsPage } from "./pages/Models";
import { PasswordPage } from "./pages/Password";
import { UsersPage } from "./pages/Users";

function Guard({ need, children }: { need: Capability; children: React.ReactNode }) {
  const can = useCan();
  return can(need) ? children : <Result status="403" title="You don't have access to this page" />;
}

export function App() {
  const me = useMe();
  if (me.isPending)
    return (
      <div className="centered">
        <Spin size="large" />
      </div>
    );
  if (me.error instanceof ApiError && me.error.status === 401) return <LoginPage />;
  if (me.error)
    return (
      <Result
        status="warning"
        title="The platform is not reachable"
        subTitle={me.error.message}
        extra={<Button onClick={() => void me.refetch()}>Try again</Button>}
      />
    );
  if (me.data.must_change_password) return <PasswordPage forced />;
  return (
    <Routes>
      <Route element={<Shell />}>
        <Route index element={<DashboardPage />} />
        <Route path="models" element={<ModelsPage />} />
        <Route path="models/import" element={<Guard need="models.manage"><ImportPage /></Guard>} />
        <Route path="models/compare" element={<ComparePage />} />
        <Route path="models/:id" element={<ModelPage />} />
        <Route path="users" element={<Guard need="users.manage"><UsersPage /></Guard>} />
        <Route path="audit" element={<Guard need="audit.view"><AuditPage /></Guard>} />
        <Route path="health" element={<Guard need="system.view"><HealthPage /></Guard>} />
        <Route path="password" element={<PasswordPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
