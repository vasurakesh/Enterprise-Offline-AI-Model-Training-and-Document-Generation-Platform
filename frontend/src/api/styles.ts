import { useQuery } from "@tanstack/react-query";
import { api, send } from "./client";
import { readLines, type GenerationEvent } from "./generate";
import type { DocumentRow, Page } from "./types";

export interface StyleProfile {
  id: number;
  name: string;
  description: string;
  category: number | null;
  category_name: string | null;
  department: number | null;
  department_name: string | null;
  // The number of the version in use, and of the open draft.
  approved: number | null;
  approved_at: string | null;
  draft: number | null;
  document_count: number;
  can_edit: boolean;
  analysis: "idle" | "queued" | "running" | "failed";
  analysis_progress: number;
  analysis_error: string;
}

export interface StyleProfileDetail extends StyleProfile {
  unassigned: number;
  restricted: number;
}

export type RuleValue = string | string[] | [number, number];

export interface StyleRule {
  id: number;
  kind: string;
  label: string;
  group: string;
  value: RuleValue;
  text: string;
  is_enabled: boolean;
  origin: "analysis" | "person";
  support: number;
  measured: number;
  examples: { document: number; version: number; position: number; text: string; title: string }[];
}

export interface RuleKind {
  key: string;
  group: string;
  group_label: string;
  label: string;
  input: "choice" | "range" | "list" | "text";
  checked: boolean;
  whole: boolean;
  ordered: boolean;
  options: { value: string; label: string }[];
}

export interface StyleVersionSummary {
  number: number;
  status: "draft" | "approved" | "retired";
  note: string;
  rule_count: number;
  created_by: string;
  created_at: string;
  approved_by: string | null;
  approved_at: string | null;
}

export interface StyleVersion extends Omit<StyleVersionSummary, "rule_count"> {
  profile: number;
  profile_name: string;
  rules: StyleRule[];
  sources: { document: number; version: number; score: number | null; title: string }[];
  figures: Partial<Record<"documents" | "length" | "sentence_length" | "paragraph_length" | "passive" | "we" | "i", number>>;
  notices: string[];
}

export interface Term {
  id: number;
  term: string;
  abbreviation: string;
  avoid: string[];
  note: string;
  status: "approved" | "rejected";
  department: number | null;
  department_name: string | null;
  can_edit: boolean;
}

export interface TermSuggestion {
  term: string;
  abbreviation: string;
  avoid: string[];
  documents: number;
  uses: number;
}

const isBusy = (profile?: StyleProfile) => profile?.analysis === "queued" || profile?.analysis === "running";

// Every key begins with "styles", so that one refresh covers them all.
export const useStyles = () =>
  useQuery({
    queryKey: ["styles"],
    queryFn: () => api.get<StyleProfile[]>("/style-profiles/"),
    // Live events deliver progress. Polling covers a socket that is down.
    refetchInterval: (state) => (state.state.data?.some(isBusy) ? 5000 : false),
  });

export const useStyle = (id: number) =>
  useQuery({
    queryKey: ["styles", id],
    queryFn: () => api.get<StyleProfileDetail>(`/style-profiles/${id}/`),
    refetchInterval: (state) => (isBusy(state.state.data) ? 5000 : false),
  });

export const useStyleVersion = (id: number, number: number | null | undefined) =>
  useQuery({
    queryKey: ["styles", id, "version", number],
    queryFn: () => api.get<StyleVersion>(`/style-profiles/${id}/versions/${number}/`),
    enabled: !!id && !!number,
  });

export const useStyleVersions = (id: number) =>
  useQuery({ queryKey: ["styles", id, "versions"], queryFn: () => api.get<StyleVersionSummary[]>(`/style-profiles/${id}/versions/`) });

export const useStyleDocuments = (id: number, page: number) =>
  useQuery({ queryKey: ["styles", id, "documents", page], queryFn: () => api.get<Page<DocumentRow>>(`/style-profiles/${id}/documents/?page=${page}`) });

export const useStyleSuggestions = (enabled: boolean) =>
  useQuery({
    queryKey: ["styles", "suggestions"],
    queryFn: () => api.get<{ id: number; name: string; documents: number }[]>("/style-profiles/suggestions/"),
    enabled,
  });

export const useRuleKinds = () =>
  useQuery({ queryKey: ["style-rule-kinds"], queryFn: () => api.get<RuleKind[]>("/style-rule-kinds/"), staleTime: Infinity });

export const useTerms = () => useQuery({ queryKey: ["terms"], queryFn: () => api.get<Term[]>("/terms/") });

export const useTermSuggestions = (enabled: boolean, search: string) =>
  useQuery({
    queryKey: ["terms", "suggestions", search],
    queryFn: () => api.get<TermSuggestion[]>(`/terms/suggestions/?search=${encodeURIComponent(search)}`),
    enabled,
  });

// ------------------------------------------------------------------ writing

export interface StyleCard {
  id: number;
  name: string;
  version: number;
  reason: string;
}

export interface Finding {
  rule: number;
  kind: string;
  text: string;
  status: "passed" | "failed" | "open";
  detail: string;
}

export interface StyleReport {
  profile: StyleCard;
  // Percent of the rules that could be checked. Null when none could.
  score: number | null;
  findings: Finding[];
  terms: { found: string; use: string; count: number }[];
  facts: { missing: string[]; added: string[]; open: string[] } | null;
  words: number;
  sentences: number;
}

export interface StyleRequest {
  text: string;
  profile: number | null;
  whole: boolean;
  original?: string | null;
}

export interface WriteRequest extends StyleRequest {
  mode: "rewrite" | "draft";
  wish: string;
  model: number | null;
}

export type WriteEvent =
  | { type: "profile"; profile: StyleCard; model: string }
  | { type: "step"; text: string }
  | { type: "final"; text: string; report: StyleReport; before: number | null; notices: string[] }
  | GenerationEvent;

export const checkStyle = (body: StyleRequest) => api.post<StyleReport>("/style-check/", body);

export async function* write(body: WriteRequest, signal: AbortSignal) {
  const response = await send("POST", "/write/", {
    body: JSON.stringify(body),
    headers: { "Content-Type": "application/json" },
    signal,
  });
  yield* readLines<WriteEvent>(response.body!);
}
