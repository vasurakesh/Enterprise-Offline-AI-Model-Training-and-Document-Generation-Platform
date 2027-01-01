import { Alert, Button, Flex, Tag, Typography } from "antd";
import { createContext, useContext } from "react";
import Markdown, { type Components } from "react-markdown";
import { Link } from "react-router";
import remarkGfm from "remark-gfm";
import { placeLink, type AnySource, type ChatMessage, type CheckResult } from "../api/retrieval";

const OpenSource = createContext<(number: number) => void>(() => undefined);

const components: Components = {
  a: ({ href, children }) => <Anchor href={href}>{children}</Anchor>,
  // An answer must never make the browser load something.
  img: ({ alt }) => <>{alt}</>,
};
const plugins = [remarkGfm];

function Anchor({ href, children }: { href?: string; children?: React.ReactNode }) {
  const open = useContext(OpenSource);
  const source = /^#source-(\d+)$/.exec(href ?? "")?.[1];
  // Other links are shown as text: the platform works offline, and a model can invent addresses.
  if (!source) return <>{children}</>;
  return (
    <button type="button" className="citation" aria-label={`Show source ${source}`} onClick={() => open(Number(source))}>
      {children}
    </button>
  );
}

/** The model's text with its source numbers as buttons. HTML in it is shown as text, never run. */
export function AnswerText({ text, onSource }: { text: string; onSource?: (number: number) => void }) {
  const linked = onSource ? text.replace(/\[(\d{1,3})\](?!\()/g, "[$1](#source-$1)") : text;
  return (
    <div className="answer">
      <OpenSource.Provider value={onSource ?? (() => undefined)}>
        <Markdown remarkPlugins={plugins} components={components}>
          {linked}
        </Markdown>
      </OpenSource.Provider>
    </div>
  );
}

const ISSUE = {
  unsupported: () => "The cited source says something else, or only part of this",
  number: (detail: string) => `Not in the cited source: ${detail}`,
  uncited: () => "No source says this clearly",
  outdated: (detail: string) => `Source ${detail} has been replaced by a newer document`,
};

/** Says how far the answer is covered by its sources. The check compares words and numbers only. */
export function CheckNote({ check }: { check: CheckResult }) {
  const issues = check.issues ?? [];
  if (check.status === "supported")
    return (
      <div>
        <Tag color="success">Matches its sources</Tag>
      </div>
    );
  if (check.status !== "partly" && check.status !== "unsupported") return null;
  return (
    <Alert
      type={check.status === "partly" ? "warning" : "error"}
      showIcon
      title={check.status === "partly" ? "Check this answer against its sources" : "This answer is not backed by the documents"}
      description={
        issues.length > 0 && (
          <Flex vertical gap={4}>
            {issues.slice(0, 5).map((issue, index) => (
              <div key={index} style={{ overflowWrap: "anywhere" }}>
                {ISSUE[issue.kind](issue.detail)}
                {issue.sentence && `: “${issue.sentence}”`}
              </div>
            ))}
            {issues.length > 5 && <div>and {issues.length - 5} more</div>}
          </Flex>
        )
      }
    />
  );
}

export function SourceList({ sources, cited, onOpen }: { sources: AnySource[]; cited?: number[]; onOpen: (number: number) => void }) {
  const used = sources.filter((source) => !cited || cited.includes(source.number));
  const rest = sources.filter((source) => !used.includes(source));
  const list = (items: AnySource[]) =>
    items.map((source) => (
      <Button key={source.number} size="small" type="text" disabled={source.hidden} onClick={() => onOpen(source.number)} style={{ height: "auto", whiteSpace: "normal", textAlign: "start" }}>
        [{source.number}] {source.hidden ? "No longer shared with you" : [source.title, source.pages].filter(Boolean).join(", ")}
      </Button>
    ));
  return (
    <div>
      {used.length > 0 && (
        <div className="toolbar" style={{ gap: 4 }}>
          <Typography.Text type="secondary">Sources</Typography.Text>
          {list(used)}
        </div>
      )}
      {rest.length > 0 && (
        <details>
          <summary>
            <Typography.Text type="secondary">{used.length ? "Also read" : "Read, but not cited"} ({rest.length})</Typography.Text>
          </summary>
          <div className="toolbar" style={{ gap: 4 }}>
            {list(rest)}
          </div>
        </details>
      )}
    </div>
  );
}

/** One source as the model read it. */
export function SourceDetail({ source }: { source: AnySource }) {
  if (source.hidden) return <Typography.Text type="secondary">This document is no longer shared with you.</Typography.Text>;
  // The model got the section around the passage that was found.
  const at = source.text.indexOf(source.passage);
  return (
    <div className="stack">
      <div>
        <Typography.Title level={5} style={{ margin: 0 }}>
          {source.title}
        </Typography.Title>
        <Typography.Text type="secondary">{[source.reference, source.date, source.section, source.pages, `Version ${source.version}`].filter(Boolean).join(" · ")}</Typography.Text>
      </div>
      {source.superseded_by && (
        <Alert type="warning" showIcon title={<>Superseded by <Link to={`/documents/${source.superseded_by.id}`}>{source.superseded_by.title}</Link></>} />
      )}
      {source.via && <Typography.Text type="secondary">{source.via}</Typography.Text>}
      <div className="passage">
        {at < 0 ? (
          source.text
        ) : (
          <>
            {source.text.slice(0, at)}
            <mark>{source.passage}</mark>
            {source.text.slice(at + source.passage.length)}
          </>
        )}
      </div>
      <Link to={placeLink(source.document, source.position, source.version)}>
        <Button type="primary" tabIndex={-1}>
          Open in the document
        </Button>
      </Link>
    </div>
  );
}

export function Answer({ message, onSource }: { message: ChatMessage; onSource: (number: number) => void }) {
  const { content, sources, check_result: check, status, error, notices } = message;
  return (
    <div className="stack" style={{ gap: 8 }}>
      {content && <AnswerText text={content} onSource={sources.length ? onSource : undefined} />}
      {status === "running" && <Typography.Text type="secondary">This answer is being written.</Typography.Text>}
      {status === "stopped" && <Typography.Text type="secondary">Stopped before the end.</Typography.Text>}
      {error && <Alert type="error" showIcon title={error} />}
      {notices.map((notice) => (
        <Typography.Text key={notice} type="secondary">
          {notice}
        </Typography.Text>
      ))}
      {status === "done" && <CheckNote check={check} />}
      {message.intent === "model" && content && (
        <div>
          <Tag color="warning">Without documents</Tag>
          <Typography.Text type="secondary">From the model's own knowledge, which can be wrong.</Typography.Text>
        </div>
      )}
      {sources.length > 0 && <SourceList sources={sources} cited={check.cited} onOpen={onSource} />}
      {message.model_name && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {message.model_name}
          {message.model_version && ` v${message.model_version}`}
        </Typography.Text>
      )}
    </div>
  );
}
