import { PlusOutlined, SwapOutlined } from "@ant-design/icons";
import { Button, Card, Empty, Skeleton, Tag, Typography } from "antd";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { useStyles, useStyleSuggestions } from "../api/styles";
import { LoadError, PageHeader } from "../components/common";
import { LinkButton } from "../components/documents";
import { AnalysisTag, StyleDialog, styleAudience, useMayManageStyles } from "../components/styles";
import { documentCount } from "./KnowledgeBases";

export function StylesPage() {
  const navigate = useNavigate();
  const manage = useMayManageStyles();
  const query = useStyles();
  const suggestions = useStyleSuggestions(manage);
  const [creating, setCreating] = useState<{ id: number; name: string } | true | null>(null);
  return (
    <div className="stack">
      <PageHeader
        title="Writing styles"
        note="How your organization writes each kind of document, learned from documents you already have"
        actions={
          <>
            {(query.data?.length ?? 0) > 1 && (
              <LinkButton to="/styles/compare" icon={<SwapOutlined />}>
                Compare
              </LinkButton>
            )}
            {manage && (
              <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)}>
                New writing style
              </Button>
            )}
          </>
        }
      />
      <LoadError error={query.error} retry={() => void query.refetch()} />
      {query.isPending && <Skeleton active />}
      {!!suggestions.data?.length && (
        <Card size="small" title="Learn a style from your documents">
          <div className="stack" style={{ gap: 8 }}>
            <Typography.Text type="secondary">These categories have documents, but no writing style yet.</Typography.Text>
            <div className="toolbar">
              {suggestions.data.map((item) => (
                <Button key={item.id} onClick={() => setCreating(item)}>
                  {item.name} ({item.documents})
                </Button>
              ))}
            </div>
          </div>
        </Card>
      )}
      {query.data?.length === 0 && <Empty description={manage ? "No writing styles yet" : "No writing style has been approved yet"} />}
      <div className="tiles" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))" }}>
        {query.data?.map((row) => (
          <Card key={row.id} size="small" title={<Link to={`/styles/${row.id}`}>{row.name}</Link>}>
            <Typography.Paragraph ellipsis={{ rows: 2 }} type={row.description ? undefined : "secondary"}>
              {row.description || (row.category_name ? `For documents of the category ${row.category_name}` : "No description")}
            </Typography.Paragraph>
            <div style={{ marginBottom: 8 }}>
              {row.approved ? <Tag color="success">Version {row.approved} in use</Tag> : <Tag>Not in use yet</Tag>}
              {row.draft && <Tag color="warning">Draft to review</Tag>}
              <AnalysisTag profile={row} />
            </div>
            <Typography.Text type="secondary">
              {row.can_edit && `${documentCount(row.document_count)} · `}
              {styleAudience(row)}
            </Typography.Text>
          </Card>
        ))}
      </div>
      {creating && (
        <StyleDialog
          category={creating === true ? undefined : creating}
          onClose={() => setCreating(null)}
          onSaved={(profile) => {
            setCreating(null);
            navigate(`/styles/${profile.id}`);
          }}
        />
      )}
    </div>
  );
}
