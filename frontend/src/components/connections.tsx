import { useQuery } from "@tanstack/react-query";
import { Empty, Flex, Skeleton, Tag, Tooltip, Typography } from "antd";
import { Link } from "react-router";
import { api } from "../api/client";
import { placeLink, type Connections, type DocumentCard, type Entity, type LinkKind } from "../api/retrieval";
import { LoadError } from "./common";

const OUT: Record<LinkKind, string> = { supersedes: "Supersedes", superseded_by: "Superseded by", amends: "Amends", references: "Refers to" };
const IN: Record<LinkKind, string> = { supersedes: "Superseded by", superseded_by: "Supersedes", amends: "Amended by", references: "Mentioned in" };

export const EntityTag = ({ entity }: { entity: Pick<Entity, "id" | "label" | "meaning"> }) => (
  <Tooltip title={entity.meaning}>
    <Link to={`/connections/${entity.id}`}>
      <Tag>{entity.label}</Tag>
    </Link>
  </Tooltip>
);

export const CardLink = ({ card }: { card: DocumentCard }) => (
  <>
    <Link to={`/documents/${card.id}`}>{card.title}</Link>
    {card.reference && <Typography.Text type="secondary"> {card.reference}</Typography.Text>}
  </>
);

/** What a document refers to, what refers to it, and what it shares with others. */
export function DocumentConnections({ id }: { id: number }) {
  const query = useQuery({ queryKey: ["connections", id], queryFn: () => api.get<Connections>(`/documents/${id}/connections/`) });
  if (query.error) return <LoadError error={query.error} retry={() => void query.refetch()} />;
  if (!query.data) return <Skeleton active />;
  const { mentions, mentioned_by, similar, entities } = query.data;
  if (!mentions.length && !mentioned_by.length && !similar.length && !entities.length)
    return <Empty description="No connections to other documents have been found" />;
  return (
    <div className="stack">
      {mentions.length > 0 && (
        <Section title="This document mentions">
          {mentions.map((item, index) => (
            <div key={index}>
              <Tag color={item.kind === "superseded_by" ? "warning" : undefined}>{OUT[item.kind]}</Tag>
              {item.documents.length > 0 ? (
                item.documents.map((card) => <CardLink key={card.id} card={card} />)
              ) : (
                <>
                  {item.target} <Typography.Text type="secondary">(not in the repository, or not shared with you)</Typography.Text>
                </>
              )}
              <Quote text={item.sentence} to={placeLink(id, item.position)} page={item.page} />
            </div>
          ))}
        </Section>
      )}
      {mentioned_by.length > 0 && (
        <Section title="Other documents that mention it">
          {mentioned_by.map((item, index) => (
            <div key={index}>
              <Tag color={item.kind === "supersedes" ? "warning" : undefined}>{IN[item.kind]}</Tag>
              <CardLink card={item.document} />
              <Quote text={item.sentence} to={placeLink(item.document.id, item.position)} page={item.page} />
            </div>
          ))}
        </Section>
      )}
      {similar.length > 0 && (
        <Section title="Similar documents">
          {similar.map((card) => (
            <div key={card.id}>
              <CardLink card={card} />
            </div>
          ))}
        </Section>
      )}
      {entities.length > 0 && (
        <Section title="Names and terms in it">
          <div className="toolbar">
            {entities.map((entity) => (
              <EntityTag key={entity.id} entity={entity} />
            ))}
          </div>
        </Section>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <Typography.Title level={5} style={{ marginTop: 0 }}>
        {title}
      </Typography.Title>
      <Flex vertical gap={12}>
        {children}
      </Flex>
    </section>
  );
}

export function Quote({ text, to, page }: { text: string; to: string; page: number | null }) {
  return (
    <div style={{ overflowWrap: "anywhere" }}>
      <Typography.Text type="secondary">“{text}”</Typography.Text> <Link to={to}>{page === null ? "Show" : `Show on page ${page}`}</Link>
    </div>
  );
}
