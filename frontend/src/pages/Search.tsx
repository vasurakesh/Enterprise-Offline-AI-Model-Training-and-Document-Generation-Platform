import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Button, Card, Checkbox, Empty, Flex, Input, Select, Skeleton, Tag, Typography } from "antd";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api/client";
import { useCategories, useKnowledgeBases } from "../api/hooks";
import { placeLink, type Hit, type SearchRequest, type SearchResult } from "../api/retrieval";
import { LoadError, PageHeader } from "../components/common";
import { CardLink } from "../components/connections";

const FIRST = 15;
const MOST = 40;
const FOUND_BY = { meaning: "by meaning", words: "by its words", connection: "by connection" };
const PLACE = { page: "Page", slide: "Slide", sheet: "Sheet", "": "" };

/** The search is in the address, so it can be sent to a colleague and survives going back. */
export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const [text, setText] = useState(params.get("q") ?? "");
  const query = params.get("q") ?? "";
  const bases = useKnowledgeBases();
  const categories = useCategories();
  const ids = (name: string) => params.getAll(name).map(Number);
  const change = (values: Record<string, string | string[] | undefined>) => {
    const next = new URLSearchParams(params);
    next.delete("limit");
    for (const [key, value] of Object.entries(values)) {
      next.delete(key);
      for (const item of [value].flat()) if (item) next.append(key, item);
    }
    setParams(next);
  };
  const request: SearchRequest = {
    query,
    knowledge_bases: ids("knowledge_base"),
    categories: ids("category"),
    date_from: params.get("from"),
    date_to: params.get("to"),
    connections: params.has("connections"),
    limit: Number(params.get("limit")) || FIRST,
  };
  const result = useQuery({
    queryKey: ["search", request],
    queryFn: () => api.post<SearchResult>("/search/", request),
    enabled: !!query,
    placeholderData: keepPreviousData,
  });
  const data = query ? result.data : undefined;
  const good = data?.hits.filter((hit) => hit.is_relevant !== false) ?? [];
  const rest = data?.hits.filter((hit) => hit.is_relevant === false) ?? [];

  return (
    <div className="stack">
      <PageHeader title="Search" note="Finds passages by meaning and by exact words, in the documents you can open" />
      <Input.Search
        size="large"
        value={text}
        maxLength={1000}
        onChange={(event) => setText(event.target.value)}
        onSearch={(value) => change({ q: value.trim() })}
        enterButton="Search"
        loading={result.isFetching}
        placeholder="For example: how long are meters tested, or a document number"
        aria-label="Search all documents"
      />
      <div className="toolbar">
        <Select
          mode="multiple"
          style={{ minWidth: 220 }}
          placeholder="All knowledge bases"
          aria-label="Knowledge bases"
          optionFilterProp="label"
          value={ids("knowledge_base")}
          onChange={(value) => change({ knowledge_base: value.map(String) })}
          options={bases.data?.map((base) => ({ value: base.id, label: base.name }))}
        />
        <Select
          mode="multiple"
          style={{ minWidth: 180 }}
          placeholder="All categories"
          aria-label="Categories"
          optionFilterProp="label"
          value={ids("category")}
          onChange={(value) => change({ category: value.map(String) })}
          options={categories.data?.map((item) => ({ value: item.id, label: item.name }))}
        />
        <label>
          Dated from <Input type="date" style={{ width: 150 }} value={params.get("from") ?? ""} onChange={(event) => change({ from: event.target.value })} />
        </label>
        <label>
          to <Input type="date" style={{ width: 150 }} value={params.get("to") ?? ""} onChange={(event) => change({ to: event.target.value })} />
        </label>
        <Checkbox checked={params.has("connections")} onChange={(event) => change({ connections: event.target.checked ? "1" : undefined })}>
          Follow connections between documents
        </Checkbox>
      </div>
      <LoadError error={query ? result.error : null} retry={() => void result.refetch()} />
      {query && result.isPending && <Skeleton active />}
      {data && !result.error && (
        <div className="stack" style={{ opacity: result.isPlaceholderData ? 0.6 : 1 }}>
          {data.notices.map((notice) => (
            <Alert key={notice} type="info" showIcon title={notice} />
          ))}
          {data.hits.length === 0 ? (
            <Empty description="Nothing found in the documents you can open" />
          ) : (
            <Typography.Text type="secondary">
              {good.length === 0
                ? "No passage matches closely. These come nearest."
                : `${good.length} ${good.length === 1 ? "passage" : "passages"} found, in ${data.searched_documents} searched ${data.searched_documents === 1 ? "document" : "documents"}`}
            </Typography.Text>
          )}
          {(good.length ? good : rest).map((hit) => (
            <HitCard key={hit.passage} hit={hit} query={query} />
          ))}
          {good.length > 0 && rest.length > 0 && (
            <details key={query}>
              <summary>Less close matches ({rest.length})</summary>
              <div className="stack" style={{ marginTop: 12 }}>
                {rest.map((hit) => (
                  <HitCard key={hit.passage} hit={hit} query={query} />
                ))}
              </div>
            </details>
          )}
          {data.hits.length >= FIRST && data.hits.length < MOST && data.hits.length === request.limit && (
            <Button style={{ alignSelf: "center" }} onClick={() => change({ limit: String(MOST) })}>
              Show more
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

function HitCard({ hit, query }: { hit: Hit; query: string }) {
  const place = hit.page === null ? "" : `${PLACE[hit.page_kind]} ${hit.page}`;
  return (
    <Card size="small">
      <Flex vertical gap={6}>
        <div className="toolbar spread">
          <div style={{ overflowWrap: "anywhere" }}>
            <Link to={placeLink(hit.document, hit.position, hit.version)}>{hit.title}</Link>
            <br />
            <Typography.Text type="secondary">{[hit.reference, hit.document_date, hit.section.join(" › "), place].filter(Boolean).join(" · ")}</Typography.Text>
          </div>
          <Typography.Text type="secondary">Found {hit.found_by.map((way) => FOUND_BY[way]).join(" and ")}</Typography.Text>
        </div>
        {hit.superseded_by && (
          <div>
            <Tag color="warning">Superseded by</Tag>
            <CardLink card={hit.superseded_by} />
          </div>
        )}
        {hit.via && <Typography.Text type="secondary">{hit.via}</Typography.Text>}
        <div className="passage">
          <Highlighted text={hit.text} query={query} />
        </div>
      </Flex>
    </Card>
  );
}

const SMALL = new Set("the and for are was were with from that this what which when where who how does did can has have not".split(" "));

/** Marks the words of the question. Endings may differ, as they do in the search itself. */
export function Highlighted({ text, query }: { text: string; query: string }) {
  const words = (query.toLowerCase().match(/[\p{L}\p{M}\p{N}]{3,}/gu) ?? []).filter((word) => !SMALL.has(word));
  if (!words.length) return text;
  const stems = words.map((word) => (word.length > 5 ? word.slice(0, -2) : word));
  const pattern = new RegExp(`(?<![\\p{L}\\p{M}\\p{N}])((?:${stems.join("|")})[\\p{L}\\p{M}\\p{N}]{0,4})(?![\\p{L}\\p{M}\\p{N}])`, "giu");
  return text.split(pattern).map((part, index) => (index % 2 ? <mark key={index}>{part}</mark> : part));
}
