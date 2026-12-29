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

export interface Dashboard {
  default_model: { id: number; name: string; version: number | null } | null;
  activity: { id: number; time: string; actor: string | null; action: string; target: string }[];
  planned: { key: string; label: string; phase: number }[];
  // Only administrators receive the rest.
  models?: {
    installed: number;
    active: number;
    checkpoints: number;
    adapters: number;
    fine_tuned: number;
    storage_bytes: number;
  };
  imports?: { succeeded: number; failed: number; running: number };
  inference?: {
    totals: InferenceNumbers;
    series: { time: string; requests: number; output_tokens: number }[];
    by_model: (InferenceNumbers & { model_id: number; model__name: string })[];
  };
}
