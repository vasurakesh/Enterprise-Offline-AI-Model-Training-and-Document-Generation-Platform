import { CheckCircleFilled, CloseCircleFilled, MinusCircleOutlined } from "@ant-design/icons";
import { Alert, Form, InputNumber, Input, Modal, Select, Space, Tag, Tooltip, Typography } from "antd";
import { api } from "../api/client";
import { useAction, useCan, useCategories, useDocumentOptions } from "../api/hooks";
import type { Finding, RuleKind, RuleValue, StyleProfile, StyleReport } from "../api/styles";
import { number } from "../format";

export const styleAudience = (row: { department_name: string | null }) => row.department_name ?? "Whole organization";

/** Administrators without a department can't own a style or a term. */
export function useMayManageStyles() {
  const can = useCan();
  const { data } = useDocumentOptions();
  return can("styles.manage") && (can("documents.manage_all") || !!data?.own_departments.length);
}

/** For whom a style or a term holds. Department administrators can only choose their own department. */
export function DepartmentField() {
  const can = useCan();
  const { data: options } = useDocumentOptions();
  if (!options) return null;
  const all = can("documents.manage_all");
  const own = options.departments.filter((item) => options.own_departments.includes(item.id));
  return (
    <Form.Item name="department" label="Who it is for" rules={[{ required: !all, message: "Choose your department" }]}>
      <Select allowClear={all} placeholder="Whole organization" options={own.map(({ id, name }) => ({ value: id, label: name }))} />
    </Form.Item>
  );
}

export function useOnlyDepartment() {
  const can = useCan();
  const { data } = useDocumentOptions();
  return can("documents.manage_all") ? undefined : data?.own_departments[0];
}

export function AnalysisTag({ profile }: { profile: StyleProfile }) {
  if (profile.analysis === "queued") return <Tag>Waiting to read documents</Tag>;
  if (profile.analysis === "running") return <Tag color="processing">Reading documents, {profile.analysis_progress}%</Tag>;
  if (profile.analysis === "failed")
    return (
      <Tooltip title={profile.analysis_error}>
        <Tag color="error">Analysis failed</Tag>
      </Tooltip>
    );
  return null;
}

// ------------------------------------------------------------------ the form for a profile

export function StyleDialog({ profile, category, onClose, onSaved }: { profile?: StyleProfile; category?: { id: number; name: string }; onClose: () => void; onSaved: (profile: StyleProfile) => void }) {
  const [form] = Form.useForm();
  const categories = useCategories();
  const { data: options } = useDocumentOptions();
  const only = useOnlyDepartment();
  const chosen = Form.useWatch("category", form) as number | undefined;
  const save = useAction(
    (values: Record<string, unknown>) => {
      const body = { name: values.name, description: values.description ?? "", category: values.category ?? null, department: values.department ?? null };
      return profile ? api.patch<StyleProfile>(`/style-profiles/${profile.id}/`, body) : api.post<StyleProfile>("/style-profiles/", { ...body, use_category: !!values.category });
    },
    { done: profile ? "Writing style saved" : "Writing style created", refresh: ["styles"], onSuccess: onSaved },
  );
  if (!options) return null;
  return (
    <Modal open title={profile ? "Edit writing style" : "New writing style"} okText="Save" confirmLoading={save.isPending} onOk={() => form.submit()} onCancel={onClose}>
      <Form
        form={form}
        layout="vertical"
        initialValues={profile ? { ...profile, category: profile.category ?? undefined, department: profile.department ?? undefined } : { name: category?.name, category: category?.id, department: only }}
        onFinish={(values) => save.mutate(values)}
      >
        <Form.Item name="name" label="Name" rules={[{ required: true, whitespace: true, message: "Enter a name" }]}>
          <Input maxLength={120} />
        </Form.Item>
        <Form.Item name="description" label="Description">
          <Input.TextArea rows={2} maxLength={2000} />
        </Form.Item>
        <Form.Item
          name="category"
          label="Document category"
          extra={
            profile || !chosen
              ? "Texts of this category get this style when nobody chooses another one."
              : "The documents of this category that are shared with others are read right away, and their common rules become a draft."
          }
        >
          <Select allowClear optionFilterProp="label" showSearch placeholder="None" options={categories.data?.map(({ id, name }) => ({ value: id, label: name }))} />
        </Form.Item>
        <DepartmentField />
      </Form>
    </Modal>
  );
}

// ------------------------------------------------------------------ rules

export const ListInput = (props: { value?: string[]; onChange?: (value: string[]) => void; id?: string; options?: { value: string; label: string }[]; placeholder?: string }) => {
  const { options, placeholder, ...rest } = props;
  return options?.length ? (
    <Select {...rest} mode="multiple" optionFilterProp="label" options={options} />
  ) : (
    <Select {...rest} mode="tags" open={false} suffixIcon={null} placeholder={placeholder ?? "Type an entry and press Enter"} />
  );
};

function RangeInput({ value, onChange }: { value?: [number | null, number | null]; onChange?: (value: [number | null, number | null]) => void }) {
  const [low, high] = value ?? [null, null];
  return (
    <Space>
      <InputNumber aria-label="From" min={1} precision={0} value={low} onChange={(next) => onChange?.([next, high])} />
      to
      <InputNumber aria-label="To" min={1} precision={0} value={high} onChange={(next) => onChange?.([low, next])} />
    </Space>
  );
}

/** Changes the value of a rule, or adds one when `kinds` offers a choice. */
export function RuleDialog(props: { kinds: RuleKind[]; kind?: string; value?: RuleValue; saving: boolean; onSave: (kind: string, value: RuleValue) => void; onClose: () => void }) {
  const [form] = Form.useForm();
  const key = (Form.useWatch("kind", form) as string | undefined) ?? props.kind;
  const kind = props.kinds.find((item) => item.key === key);
  const groups = [...new Set(props.kinds.map((item) => item.group_label))];
  return (
    <Modal open title={props.kind ? kind?.label : "Add a rule"} okText="Save" confirmLoading={props.saving} onOk={() => form.submit()} onCancel={props.onClose}>
      <Form form={form} layout="vertical" initialValues={{ kind: props.kind, value: props.value }} onFinish={(values) => props.onSave(values.kind ?? props.kind, values.value)}>
        {!props.kind && (
          <Form.Item name="kind" label="What is it about?" rules={[{ required: true, message: "Choose a kind of rule" }]}>
            <Select
              showSearch
              optionFilterProp="label"
              onChange={() => form.setFieldValue("value", undefined)}
              options={groups.map((label) => ({ label, options: props.kinds.filter((item) => item.group_label === label).map((item) => ({ value: item.key, label: item.label })) }))}
            />
          </Form.Item>
        )}
        {kind && (
          <Form.Item
            key={kind.key}
            name="value"
            label={kind.input === "text" ? "The rule, as an instruction to a writer" : "Value"}
            rules={[{ required: true, message: "Enter a value" }]}
            extra={[kind.ordered && "The order counts.", !kind.checked && "The platform follows this rule when it writes, but can't check it."].filter(Boolean).join(" ")}
          >
            {kind.input === "choice" ? (
              <Select options={kind.options} />
            ) : kind.input === "range" ? (
              <RangeInput />
            ) : kind.input === "text" ? (
              <Input.TextArea rows={3} maxLength={500} placeholder="For example: Never use capital letters for emphasis." />
            ) : (
              <ListInput options={kind.options} />
            )}
          </Form.Item>
        )}
      </Form>
    </Modal>
  );
}

// ------------------------------------------------------------------ the result of a check

const ICON = {
  passed: <CheckCircleFilled style={{ color: "#389e0d" }} aria-label="Followed" />,
  failed: <CloseCircleFilled style={{ color: "#cf1322" }} aria-label="Not followed" />,
  open: <MinusCircleOutlined style={{ opacity: 0.6 }} aria-label="Not checked" />,
};

const Findings = ({ rows }: { rows: Finding[] }) => (
  <ul className="findings">
    {rows.map((row) => (
      <li key={row.rule}>
        {ICON[row.status]}
        <div>
          {row.text}
          {row.detail && (
            <>
              <br />
              <Typography.Text type="secondary">{row.detail}</Typography.Text>
            </>
          )}
        </div>
      </li>
    ))}
  </ul>
);

const Facts = ({ label, items }: { label: string; items: string[] }) =>
  items.length > 0 && (
    <div>
      {label}{" "}
      {items.map((item) => (
        <Tag key={item} style={{ marginBottom: 4, whiteSpace: "normal" }}>
          {item}
        </Tag>
      ))}
    </div>
  );

export function Report({ report, before }: { report: StyleReport; before?: number | null }) {
  const by = (status: Finding["status"]) => report.findings.filter((item) => item.status === status);
  const [failed, passed, open] = [by("failed"), by("passed"), by("open")];
  const { facts, terms } = report;
  const changed = !!facts && facts.missing.length + facts.added.length > 0;
  return (
    <div className="stack" style={{ gap: 12 }}>
      <div>
        <Typography.Title level={4} style={{ margin: 0 }}>
          {report.score === null ? "Too short to check" : `${number(report.score)}% of the checked rules are followed`}
        </Typography.Title>
        <Typography.Text type="secondary">
          {[
            before != null && before !== report.score && `The original text: ${number(before)}%`,
            `${report.profile.name}, version ${report.profile.version}`,
            report.profile.reason,
            `${number(report.words)} words`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </Typography.Text>
      </div>
      {changed && (
        <Alert
          type="warning"
          showIcon
          title="Facts differ from your text. Check them."
          description={
            <div className="stack" style={{ gap: 4 }}>
              <Facts label="Missing now:" items={facts.missing} />
              <Facts label="Not in your text:" items={facts.added} />
            </div>
          }
        />
      )}
      {facts && !changed && (
        <Alert type="success" showIcon title="Numbers, dates and names match your text" description="The meaning of the sentences can't be checked automatically, so read the result before you use it." />
      )}
      {facts && facts.open.length > 0 && <Alert type="info" showIcon title="Fill in" description={<Facts label="" items={facts.open} />} />}
      {terms.length > 0 && (
        <Alert type="warning" showIcon title="Other words than the approved terms" description={terms.map((item) => `“${item.found}”: use “${item.use}”`).join("; ")} />
      )}
      {failed.length > 0 && <Findings rows={failed} />}
      {passed.length > 0 && (
        <details>
          <summary>{passed.length} followed</summary>
          <Findings rows={passed} />
        </details>
      )}
      {open.length > 0 && (
        <details>
          <summary>{open.length} not checked</summary>
          <Typography.Text type="secondary">These don't apply to this text, or only a person can judge them.</Typography.Text>
          <Findings rows={open} />
        </details>
      )}
    </div>
  );
}
