/** What a document calls its pages. Empty when it has none. */
export type PageKind = "page" | "slide" | "sheet" | "";

export interface User {
  id: number;
  username: string;
  first_name: string;
  last_name: string;
  email: string;
  role: string;
  role_name: string;
  department: number | null;
  department_name: string | null;
  is_active: boolean;
  must_change_password: boolean;
  last_login: string | null;
}

export type Capability =
  | "dashboard.view"
  | "models.view"
  | "models.use"
  | "models.manage"
  | "models.delete"
  | "models.export"
  | "documents.view"
  | "documents.upload"
  | "documents.manage"
  | "documents.manage_all"
  | "knowledge.view"
  | "knowledge.manage"
  | "styles.view"
  | "styles.manage"
  | "users.manage"
  | "audit.view"
  | "system.view";

export interface Me extends User {
  capabilities: Capability[];
}

export interface Role {
  slug: string;
  name: string;
  description: string;
  permissions: string[];
}

export interface Department {
  id: number;
  code: string;
  name: string;
  description: string;
  user_count: number;
}

export interface Page<T> {
  count: number;
  results: T[];
}

export interface AuditEntry {
  id: number;
  created_at: string;
  actor_name: string | null;
  action: string;
  target_type: string;
  target_label: string;
  ip_address: string | null;
  metadata: Record<string, unknown>;
}

export type ModelKind = "runtime" | "checkpoint" | "adapter";
export type CompatibilityStatus = "ready" | "needs_conversion" | "needs_checkpoint" | "unsupported";
export type Parameters = Record<string, number | string[]>;

export interface Model {
  id: number;
  name: string;
  description: string;
  kind: ModelKind;
  origin: "discovered" | "imported" | "cloned" | "customized" | "fine_tuned";
  parent: number | null;
  parent_name: string | null;
  architecture: string;
  parameter_size: string;
  quantization: string;
  context_length: number | null;
  size_bytes: number;
  digest: string;
  is_active: boolean;
  is_default: boolean;
  is_training_base: boolean;
  is_present: boolean;
  version: number | null;
  inference_status: CompatibilityStatus;
  training_status: CompatibilityStatus;
  created_at: string;
  updated_at: string;
}

export interface ModelVersion {
  id: number;
  number: number;
  system_prompt: string;
  parameters: Parameters;
  note: string;
  created_by: string | null;
  created_at: string;
}

export interface Verdict {
  status: CompatibilityStatus;
  summary: string;
  steps: string[];
}

export interface ModelDetail extends Model {
  details: {
    capabilities?: string[];
    template?: string;
    license?: string;
    files?: { name: string; size: number; sha256: string }[];
    checkpoint?: { base_model: string; model_type: string; lora: Record<string, unknown> };
  };
  created_by: string | null;
  compatibility: { inference: Verdict; training: Verdict };
  current_version: ModelVersion | null;
  derived: { id: number; name: string; origin: string }[];
  weights_exportable: boolean;
  matching_checkpoints: { id: number; name: string; parameter_size: string }[];
}

export interface ModelJob {
  id: number;
  name: string;
  status: "queued" | "running" | "succeeded" | "failed";
  step: string;
  progress: number;
  error: string;
  model: number | null;
  created_by: string;
  created_at: string;
}

export interface ServerFile {
  path: string;
  type: string;
  size: number;
}

export type DocumentStatus = "queued" | "processing" | "ready" | "failed";
export type Visibility = "private" | "department" | "organization";

export interface VersionSummary {
  number: number;
  filename: string;
  format: string;
  format_label: string;
  size_bytes: number;
  status: DocumentStatus;
  step: string;
  progress: number;
  error: string;
  page_count: number | null;
  page_kind: PageKind;
  ocr_pages: number;
}

export interface DocumentVersion extends VersionSummary {
  id: number;
  note: string;
  sha256: string;
  warnings: string[];
  preview_count: number;
  ocr_confidence: number | null;
  word_count: number;
  headers: string[];
  footers: string[];
  metadata: Record<string, string>;
  created_by: string;
  created_at: string;
  processed_at: string | null;
}

export interface DocumentRow {
  id: number;
  title: string;
  reference: string;
  author: string;
  document_date: string | null;
  category: number | null;
  category_name: string | null;
  category_confidence: number | null;
  tags: string[];
  source_path: string;
  owner: string;
  department: number | null;
  department_name: string | null;
  visibility: Visibility;
  latest: VersionSummary | null;
  current: number | null;
  can_edit: boolean;
  created_at: string;
}

export interface DocumentDetail extends DocumentRow {
  description: string;
  category_evidence: string[];
  shared_departments: number[];
  shared_department_names: string[];
  knowledge_bases: { id: number; name: string }[];
  search_index: { status: IndexStatus; error: string; passages: number; is_partial: boolean } | null;
}

export type IndexStatus = "queued" | "running" | "ready" | "failed";

export interface Block {
  position: number;
  kind: "heading" | "paragraph" | "list_item" | "table" | "image" | "note";
  level: number | null;
  marker: string;
  text: string;
  page: number | null;
  section: string[];
  table: { header: string[]; rows: string[][]; sheet: string; range: string; formulas: Record<string, string> } | null;
  image: string;
  ocr: boolean;
}

export type OutlineItem = Pick<Block, "position" | "level" | "marker" | "text" | "page">;

export interface DocumentCategory {
  id: number;
  slug: string;
  name: string;
  description: string;
  phrases: string[];
  document_count: number;
}

export interface KnowledgeBase {
  id: number;
  name: string;
  description: string;
  kind: "department" | "project" | "category" | "domain";
  department: number | null;
  department_name: string | null;
  visibility: Visibility;
  shared_departments: number[];
  document_count: number;
  ready_count: number;
  searchable_count: number;
  can_edit: boolean;
  created_by: string;
  updated_at: string;
}

export interface DocumentOptions {
  departments: { id: number; name: string }[];
  own_departments: number[];
  visibilities: Visibility[];
  can_share: boolean;
  knowledge_bases: { id: number; name: string }[];
  extensions: string[];
  max_bytes: number;
}

export interface DocumentStats {
  total: number;
  processed: number;
  processing: number;
  searchable: number;
  failed: number;
  words: number;
  storage_bytes: number;
  knowledge_bases: number;
  by_category: { id: number | null; name: string | null; count: number }[];
}

export interface HealthReport {
  healthy: boolean;
  checks: {
    key: string;
    label: string;
    state: "ok" | "warning" | "failed";
    detail: string;
    required: boolean;
    ms: number;
  }[];
}

export interface SystemSample {
  created_at: string;
  cpu_percent: number;
  ram_used: number;
  ram_total: number;
  disk_used: number;
  disk_total: number;
  gpu_percent: number | null;
  gpu_memory_used: number | null;
  gpu_memory_total: number | null;
  gpus: { index: number; name: string; percent: number | null; temperature: number | null }[];
}

export interface SystemData {
  latest: SystemSample | null;
  history: { time: string; cpu: number; ram: number; gpu: number | null; gpu_memory: number | null }[];
}

export interface InferenceNumbers {
  requests: number;
  failed: number;
  output_tokens: number;
  tokens_per_second: number | null;
  first_token_ms: number | null;
}

export interface IndexNumbers {
  indexed: number;
  waiting: number;
  failed: number;
  passages: number;
  // Null when the search services don't answer.
  vectors: number | null;
  embedding_model: string | null;
  reranker: string | null;
  dimensions: number | null;
}

export interface Dashboard {
  default_model: { id: number; name: string; version: number | null } | null;
  activity: { id: number; time: string; actor: string | null; action: string; target: string }[];
  planned: { key: string; label: string; phase: number }[];
  documents?: DocumentStats;
  // Only administrators receive the rest.
  models?: {
    installed: number;
    active: number;
    checkpoints: number;
    adapters: number;
    fine_tuned: number;
    storage_bytes: number;
  };
  search_index?: IndexNumbers;
  imports?: { succeeded: number; failed: number; running: number };
  inference?: {
    totals: InferenceNumbers;
    series: { time: string; requests: number; output_tokens: number }[];
    by_model: (InferenceNumbers & { model_id: number; model__name: string })[];
  };
}
