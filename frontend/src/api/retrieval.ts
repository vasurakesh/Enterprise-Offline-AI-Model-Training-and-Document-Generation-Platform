import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api, send } from "./client";
import { readLines, type GenerationEvent } from "./generate";
import type { Page, PageKind } from "./types";

// ------------------------------------------------------------------ search

export interface DocumentCard {
  id: number;
  title: string;
  reference: string;
}

export interface SearchRequest {
  query: string;
  knowledge_bases?: number[];
  documents?: number[];
  categories?: number[];
  date_from?: string | null;
  date_to?: string | null;
  connections?: boolean;
  limit?: number;
}

export interface Hit {
  passage: number;
  document: number;
  title: string;
  reference: string;
  category: string | null;
  document_date: string | null;
  version: number;
  text: string;
  section: string[];
  page: number | null;
  page_end: number | null;
  page_kind: PageKind;
  position: number;
  found_by: ("meaning" | "words" | "connection")[];
  via: string;
  // False for passages that only come nearest. Null when nothing could judge them.
  is_relevant: boolean | null;
  superseded_by: DocumentCard | null;
}

export interface SearchResult {
  queries: string[];
  searched_documents: number;
  notices: string[];
  ms: number;
  hits: Hit[];
}

// ------------------------------------------------------------------ connections

export interface Entity {
  id: number;
  kind: "name" | "term";
  label: string;
  meaning: string;
  document_count: number;
}

export interface EntityDetail extends Entity {
  documents: { id: number; title: string; passages: number; examples: { text: string; page: number | null; position: number }[] }[];
  together: (Omit<Entity, "document_count"> & { shared: number })[];
}

export type LinkKind = "supersedes" | "superseded_by" | "amends" | "references";

interface Mention {
  kind: LinkKind;
  sentence: string;
  page: number | null;
  position: number;
}

export interface Connections {
  mentions: (Mention & { target: string; documents: DocumentCard[] })[];
  mentioned_by: (Mention & { document: DocumentCard })[];
  similar: (DocumentCard & { similarity: number })[];
  entities: Entity[];
}

/** Opens a document at one place in it. */
export const placeLink = (document: number, position: number, version?: number) =>
  `/documents/${document}?${version ? `version=${version}&` : ""}position=${position}`;

// ------------------------------------------------------------------ chat

export interface Source {
  number: number;
  hidden?: false;
  document: number;
  title: string;
  reference: string;
  date: string;
  version: number;
  section: string;
  pages: string;
  position: number;
  passage: string;
  text: string;
  via: string;
  superseded_by: DocumentCard | null;
}

/** A source the reader may no longer open. */
export interface HiddenSource {
  number: number;
  hidden: true;
}

export type AnySource = Source | HiddenSource;

export interface CheckResult {
  status?: "supported" | "partly" | "unsupported" | "refused";
  cited?: number[];
  removed?: number;
  added?: number;
  issues?: { kind: "unsupported" | "number" | "uncited" | "outdated"; sentence: string; detail: string }[];
}

export interface ChatMessage {
  id: number;
  role: "user" | "assistant";
  content: string;
  status: "running" | "done" | "failed" | "stopped";
  error: string;
  intent: string;
  sources: AnySource[];
  check_result: CheckResult;
  notices: string[];
  model_name: string | null;
  model_version: number | null;
  created_at: string;
}

export interface AskOptions {
  mode: "documents" | "model";
  thorough: boolean;
  model: number | null;
  knowledge_bases: number[];
  documents: number[];
}

export interface Conversation {
  id: number;
  title: string;
  options: Partial<AskOptions>;
  updated_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: ChatMessage[];
}

export type ChatEvent =
  | { type: "start"; message: number }
  | { type: "step"; text: string }
  | { type: "sources"; sources: Source[] }
  | { type: "final"; message: ChatMessage }
  | GenerationEvent;

export async function* ask(conversation: number, body: AskOptions & { content: string }, signal: AbortSignal) {
  const response = await send("POST", `/conversations/${conversation}/ask/`, {
    body: JSON.stringify(body),
    headers: { "Content-Type": "application/json" },
    signal,
  });
  yield* readLines<ChatEvent>(response.body!);
}

export const useConversations = () =>
  useInfiniteQuery({
    queryKey: ["conversations"],
    queryFn: ({ pageParam }) => api.get<Page<Conversation>>(`/conversations/?page=${pageParam}`),
    initialPageParam: 1,
    getNextPageParam: (_, pages) => (pages.reduce((sum, page) => sum + page.results.length, 0) < pages[0]!.count ? pages.length + 1 : undefined),
  });

export const useConversation = (id: number | null) =>
  useQuery({
    queryKey: ["conversation", id],
    queryFn: () => api.get<ConversationDetail>(`/conversations/${id}/`),
    enabled: id !== null,
    // An answer that is being written elsewhere, or is just being stopped, is stored in a moment.
    refetchInterval: (state) => (state.state.data?.messages.at(-1)?.status === "running" ? 2000 : false),
  });
