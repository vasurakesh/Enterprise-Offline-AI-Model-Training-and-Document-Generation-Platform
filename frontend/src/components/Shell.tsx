import {
  ApartmentOutlined,
  AuditOutlined,
  BookOutlined,
  BulbOutlined,
  DashboardOutlined,
  DatabaseOutlined,
  ExperimentOutlined,
  FileTextOutlined,
  FontSizeOutlined,
  FormOutlined,
  HeartOutlined,
  MenuOutlined,
  MessageOutlined,
  SearchOutlined,
  TagsOutlined,
  TeamOutlined,
  UserOutlined,
} from "@ant-design/icons";
import { Button, Drawer, Dropdown, Grid, Layout, Menu, Tag, Typography, type MenuProps } from "antd";
import { useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router";
import { api } from "../api/client";
import { useAction, useCan, useMe } from "../api/hooks";
import type { Capability } from "../api/types";
import { useLiveEvents } from "../live";
import { useThemeMode } from "../theme";

const PAGES: { key: string; label: string; icon: React.ReactNode; need: Capability }[] = [
  { key: "/", label: "Dashboard", icon: <DashboardOutlined />, need: "dashboard.view" },
  { key: "/chat", label: "AI chat", icon: <MessageOutlined />, need: "models.use" },
  { key: "/write", label: "Write in style", icon: <FormOutlined />, need: "models.use" },
  { key: "/search", label: "Search", icon: <SearchOutlined />, need: "documents.view" },
  { key: "/documents", label: "Documents", icon: <FileTextOutlined />, need: "documents.view" },
  { key: "/knowledge-bases", label: "Knowledge bases", icon: <BookOutlined />, need: "knowledge.view" },
  { key: "/connections", label: "Names and terms", icon: <ApartmentOutlined />, need: "documents.view" },
  { key: "/styles", label: "Writing styles", icon: <FontSizeOutlined />, need: "styles.view" },
  { key: "/terms", label: "Terminology", icon: <TagsOutlined />, need: "styles.view" },
  { key: "/models", label: "Models", icon: <DatabaseOutlined />, need: "models.view" },
  { key: "/users", label: "Users", icon: <TeamOutlined />, need: "users.manage" },
  { key: "/audit", label: "Audit log", icon: <AuditOutlined />, need: "audit.view" },
  { key: "/health", label: "System health", icon: <HeartOutlined />, need: "system.view" },
];

const PLANNED = [
  { label: "Training", icon: <ExperimentOutlined />, phase: 5 },
];

export function Shell() {
  useLiveEvents();
  const { data: me } = useMe();
  const can = useCan();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const { toggle, mode } = useThemeMode();
  const wide = Grid.useBreakpoint().lg ?? true;
  const [open, setOpen] = useState(false);
  const signOut = useAction(() => api.post("/auth/logout/"), {
    // A full reload drops everything this user loaded, so the next person can't see it.
    onSuccess: () => location.assign("/"),
  });

  const items: MenuProps["items"] = [
    ...PAGES.filter((page) => can(page.need)).map(({ key, label, icon }) => ({ key, label, icon })),
    {
      type: "group",
      label: "Planned",
      children: PLANNED.map(({ label, icon, phase }) => ({
        key: label,
        icon,
        disabled: true,
        label: (
          <span className="toolbar spread" style={{ flexWrap: "nowrap" }}>
            {label} <Tag>Phase {phase}</Tag>
          </span>
        ),
      })),
    },
  ];
  const selected = PAGES.filter((page) => page.key !== "/" && pathname.startsWith(page.key)).map((page) => page.key);
  const menu = (
    <Menu
      mode="inline"
      items={items}
      selectedKeys={selected.length ? selected : pathname === "/" ? ["/"] : []}
      style={{ borderInlineEnd: 0, background: "transparent" }}
      onClick={({ key }) => {
        setOpen(false);
        navigate(key);
      }}
    />
  );
  const brand = (
    <Typography.Text strong style={{ fontSize: 16, whiteSpace: "nowrap" }}>
      Offline AI Platform
    </Typography.Text>
  );

  return (
    <Layout style={{ minHeight: "100%" }}>
      {wide ? (
        <Layout.Sider width={232} style={{ position: "sticky", top: 0, height: "100vh", overflowY: "auto" }}>
          <div style={{ padding: "20px 24px 12px" }}>{brand}</div>
          {menu}
        </Layout.Sider>
      ) : (
        <Drawer open={open} onClose={() => setOpen(false)} placement="left" size={260} title={brand} styles={{ body: { padding: 0 } }}>
          {menu}
        </Drawer>
      )}
      <Layout>
        <Layout.Header className="toolbar spread" style={{ padding: "0 16px", height: 56, lineHeight: "normal" }}>
          <div className="toolbar">
            {!wide && <Button type="text" icon={<MenuOutlined />} aria-label="Open menu" onClick={() => setOpen(true)} />}
          </div>
          <div className="toolbar">
            <Button
              type="text"
              icon={<BulbOutlined />}
              onClick={toggle}
              aria-label={`Use the ${mode === "light" ? "dark" : "light"} theme`}
            />
            <Dropdown
              trigger={["click"]}
              menu={{
                items: [
                  { key: "role", label: me?.role_name, disabled: true },
                  { type: "divider" },
                  { key: "password", label: "Change password", onClick: () => navigate("/password") },
                  { key: "out", label: "Sign out", onClick: () => signOut.mutate() },
                ],
              }}
            >
              <Button type="text" icon={<UserOutlined />}>
                {me?.username}
              </Button>
            </Dropdown>
          </div>
        </Layout.Header>
        <Layout.Content>
          <div className="page">
            <Outlet />
          </div>
        </Layout.Content>
      </Layout>
    </Layout>
  );
}
