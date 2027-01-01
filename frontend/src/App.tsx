import { Button, Result, Spin } from "antd";
import { Navigate, Route, Routes } from "react-router";
import { ApiError } from "./api/client";
import { useCan, useMe } from "./api/hooks";
import type { Capability } from "./api/types";
import { Shell } from "./components/Shell";
import { AuditPage } from "./pages/Audit";
import { CategoriesPage } from "./pages/Categories";
import { ChatPage } from "./pages/Chat";
import { ComparePage } from "./pages/Compare";
import { ConnectionsPage, EntityPage } from "./pages/Connections";
import { DashboardPage } from "./pages/Dashboard";
import { DocumentPage } from "./pages/Document";
import { DocumentsPage } from "./pages/Documents";
import { DocumentUploadPage } from "./pages/DocumentUpload";
import { HealthPage } from "./pages/Health";
import { ImportPage } from "./pages/Import";
import { KnowledgeBasePage } from "./pages/KnowledgeBase";
import { KnowledgeBasesPage } from "./pages/KnowledgeBases";
import { LoginPage } from "./pages/Login";
import { ModelPage } from "./pages/Model";
import { ModelsPage } from "./pages/Models";
import { PasswordPage } from "./pages/Password";
import { SearchPage } from "./pages/Search";
import { StylePage } from "./pages/Style";
import { StyleComparePage } from "./pages/StyleCompare";
import { StylesPage } from "./pages/Styles";
import { TermsPage } from "./pages/Terms";
import { UsersPage } from "./pages/Users";
import { WritePage } from "./pages/Write";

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
        <Route path="chat/:id?" element={<Guard need="models.use"><ChatPage /></Guard>} />
        <Route path="search" element={<Guard need="documents.view"><SearchPage /></Guard>} />
        <Route path="connections" element={<Guard need="documents.view"><ConnectionsPage /></Guard>} />
        <Route path="connections/:id" element={<Guard need="documents.view"><EntityPage /></Guard>} />
        <Route path="documents" element={<Guard need="documents.view"><DocumentsPage /></Guard>} />
        <Route path="documents/upload" element={<Guard need="documents.upload"><DocumentUploadPage /></Guard>} />
        <Route path="documents/categories" element={<Guard need="documents.manage_all"><CategoriesPage /></Guard>} />
        <Route path="documents/:id" element={<Guard need="documents.view"><DocumentPage /></Guard>} />
        <Route path="knowledge-bases" element={<Guard need="knowledge.view"><KnowledgeBasesPage /></Guard>} />
        <Route path="knowledge-bases/:id" element={<Guard need="knowledge.view"><KnowledgeBasePage /></Guard>} />
        <Route path="write" element={<Guard need="models.use"><WritePage /></Guard>} />
        <Route path="styles" element={<Guard need="styles.view"><StylesPage /></Guard>} />
        <Route path="styles/compare" element={<Guard need="styles.view"><StyleComparePage /></Guard>} />
        <Route path="styles/:id" element={<Guard need="styles.view"><StylePage /></Guard>} />
        <Route path="terms" element={<Guard need="styles.view"><TermsPage /></Guard>} />
        <Route path="users" element={<Guard need="users.manage"><UsersPage /></Guard>} />
        <Route path="audit" element={<Guard need="audit.view"><AuditPage /></Guard>} />
        <Route path="health" element={<Guard need="system.view"><HealthPage /></Guard>} />
        <Route path="password" element={<PasswordPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
