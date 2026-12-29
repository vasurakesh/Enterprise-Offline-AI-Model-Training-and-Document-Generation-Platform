import { CheckCircleFilled, CloseCircleFilled, ExclamationCircleFilled, SwapOutlined } from "@ant-design/icons";
import { Alert, Button, Tag, Typography } from "antd";
import type { CompatibilityStatus, ModelKind } from "../api/types";

export function PageHeader(props: { title: React.ReactNode; note?: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <div className="toolbar spread" style={{ marginBottom: 16 }}>
      <div>
        <Typography.Title level={3} style={{ margin: 0 }}>
          {props.title}
        </Typography.Title>
        {props.note && <Typography.Text type="secondary">{props.note}</Typography.Text>}
      </div>
      <div className="toolbar">{props.actions}</div>
    </div>
  );
}

export function LoadError({ error, retry }: { error: Error | null; retry: () => void }) {
  if (!error) return null;
  return (
    <Alert type="error" showIcon title={error.message} action={<Button size="small" onClick={retry}>Try again</Button>} />
  );
}

const STATUS: Record<CompatibilityStatus, { color: string; label: string; icon: React.ReactNode }> = {
  ready: { color: "success", label: "Ready", icon: <CheckCircleFilled /> },
  needs_conversion: { color: "warning", label: "Needs conversion", icon: <SwapOutlined /> },
  needs_checkpoint: { color: "warning", label: "Needs checkpoint", icon: <ExclamationCircleFilled /> },
  unsupported: { color: "default", label: "Not supported", icon: <CloseCircleFilled /> },
};

export function StatusTag({ status }: { status: CompatibilityStatus }) {
  const { color, label, icon } = STATUS[status];
  return (
    <Tag color={color} icon={icon}>
      {label}
    </Tag>
  );
}

export const KIND_LABEL: Record<ModelKind, string> = {
  runtime: "Ollama model",
  checkpoint: "Training checkpoint",
  adapter: "LoRA adapter",
};

export const ORIGIN_LABEL: Record<string, string> = {
  discovered: "Found in Ollama",
  imported: "Imported",
  cloned: "Cloned",
  customized: "Customized",
  fine_tuned: "Fine-tuned",
};
