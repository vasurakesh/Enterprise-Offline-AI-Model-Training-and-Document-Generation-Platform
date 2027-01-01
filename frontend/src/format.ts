export function bytes(value: number | null | undefined): string {
  if (!value) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const index = Math.min(units.length - 1, Math.floor(Math.log(value) / Math.log(1024)));
  const amount = value / 1024 ** index;
  return `${amount.toFixed(amount < 10 && index > 0 ? 1 : 0)} ${units[index]}`;
}

export const number = (value: number | null | undefined, digits = 0) =>
  value == null ? "–" : value.toLocaleString(undefined, { maximumFractionDigits: digits });

export const dateTime = (value: string | null | undefined) =>
  value ? new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "–";

export function ago(value: string): string {
  const seconds = Math.round((Date.now() - new Date(value).getTime()) / 1000);
  if (seconds < 60) return "just now";
  const format = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  if (seconds < 3600) return format.format(-Math.round(seconds / 60), "minute");
  if (seconds < 86400) return format.format(-Math.round(seconds / 3600), "hour");
  return format.format(-Math.round(seconds / 86400), "day");
}

const ACTIONS: Record<string, string> = {
  "auth.login": "signed in",
  "auth.logout": "signed out",
  "auth.login_failed": "failed to sign in",
  "auth.password_changed": "changed their password",
  "user.created": "created user",
  "user.updated": "updated user",
  "user.password_reset": "reset the password of",
  "document.uploaded": "uploaded",
  "document.updated": "edited",
  "document.deleted": "deleted document",
  "document.reprocessed": "processed again:",
  "document.failed": "uploaded a document that failed:",
  "document.version_added": "added a version of",
  "document.version_restored": "changed the version in use of",
  "document.downloaded": "downloaded",
  "category.created": "created category",
  "category.updated": "updated category",
  "category.deleted": "deleted category",
  "knowledge_base.created": "created knowledge base",
  "knowledge_base.updated": "updated knowledge base",
  "knowledge_base.deleted": "deleted knowledge base",
  "knowledge_base.documents_added": "added documents to",
  "knowledge_base.documents_removed": "removed documents from",
  "style.created": "created writing style",
  "style.updated": "edited writing style",
  "style.deleted": "deleted writing style",
  "style.documents_added": "added documents to writing style",
  "style.documents_removed": "removed documents from writing style",
  "style.analyzed": "analyzed the documents of writing style",
  "style.approved": "approved a version of writing style",
  "style.draft_discarded": "discarded a draft of writing style",
  "term.created": "decided on the term",
  "term.updated": "edited the term",
  "term.deleted": "deleted the term",
  "index.rebuilt": "started to rebuild the",
  "department.created": "created department",
  "department.updated": "updated department",
  "department.deleted": "deleted department",
  "model.synced": "synced models with",
  "model.updated": "edited",
  "model.cloned": "cloned a model to",
  "model.customized": "built custom model",
  "model.activated": "activated",
  "model.deactivated": "deactivated",
  "model.set_default": "made default:",
  "model.training_base_changed": "changed the training base",
  "model.deleted": "deleted model",
  "model.configured": "changed settings of",
  "model.version_restored": "restored settings of",
  "model.exported": "exported",
  "model.import_started": "started importing",
  "model.import_retried": "retried importing",
  "model.imported": "imported",
  "model.import_failed": "failed to import",
};

export const actionText = (action: string) => ACTIONS[action] ?? action;
