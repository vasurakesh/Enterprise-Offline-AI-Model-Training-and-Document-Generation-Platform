import { useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Card, Checkbox, Empty, Input, Segmented, Select, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useCan, useModels } from "../api/hooks";
import { checkStyle, useStyles, write, type StyleReport, type WriteRequest } from "../api/styles";
import { PageHeader } from "../components/common";
import { Report } from "../components/styles";

type Mode = "rewrite" | "draft" | "check";

interface Work {
  running: boolean;
  step: string;
  text: string;
  thinking: string;
  error: string;
  // The text the result is compared with. A second round still compares with the first text.
  original: string;
  report: StyleReport | null;
  before: number | null;
  notices: string[];
}

const EMPTY: Work = { running: false, step: "", text: "", thinking: "", error: "", original: "", report: null, before: null, notices: [] };
const HINT: Record<Mode, { label: string; placeholder: string; action: string }> = {
  rewrite: { label: "Your text", placeholder: "Paste or type a text. Its facts stay, its wording changes.", action: "Rewrite" },
  draft: { label: "What to write", placeholder: "For example: Write a letter to the Regional Manager. The repair of the boundary wall is approved. It must be finished by 31 October 2026.", action: "Write" },
  check: { label: "Your text", placeholder: "Paste or type a text to compare it with a writing style. Nothing is changed.", action: "Check" },
};

/** Copying also has to work without HTTPS, where browsers hide the clipboard. */
async function copy(text: string, field: HTMLTextAreaElement | null) {
  if (navigator.clipboard) return navigator.clipboard.writeText(text);
  field?.select();
  if (!document.execCommand("copy")) throw new Error();
}

function useWriting() {
  const [work, setWork] = useState<Work>(EMPTY);
  const abort = useRef<AbortController>(null);
  const client = useQueryClient();
  useEffect(() => () => abort.current?.abort(), []);
  const begin = (values: Partial<Work>) => {
    abort.current?.abort();
    const controller = (abort.current = new AbortController());
    setWork({ ...EMPTY, running: true, ...values });
    const update = (change: (old: Work) => Partial<Work>) => {
      if (abort.current === controller) setWork((old) => ({ ...old, ...change(old) }));
    };
    return { controller, update };
  };

  async function start(body: WriteRequest) {
    const { controller, update } = begin({ original: body.original ?? body.text });
    try {
      for await (const event of write(body, controller.signal)) {
        if (event.type === "step") update(() => ({ step: event.text }));
        else if (event.type === "error") update(() => ({ error: event.detail }));
        else if (event.type === "token") update((old) => ({ text: old.text + event.text }));
        else if (event.type === "thinking") update((old) => ({ thinking: old.thinking + event.text }));
        else if (event.type === "final") update(() => ({ text: event.text, report: event.report, before: event.before, notices: event.notices }));
      }
      void client.invalidateQueries({ queryKey: ["dashboard"] });
    } catch (error) {
      if (!controller.signal.aborted) update(() => ({ error: (error as Error).message }));
    } finally {
      update(() => ({ running: false }));
    }
  }

  async function check(body: { text: string; profile: number | null; whole: boolean }, original: string | null, keep: Partial<Work> = {}) {
    const { update } = begin({ ...keep, text: body.text, original: original ?? "", step: "Checking" });
    try {
      const report = await checkStyle({ ...body, original });
      update(() => ({ report }));
    } catch (error) {
      update(() => ({ error: (error as Error).message }));
    } finally {
      update(() => ({ running: false }));
    }
  }
  return { work, start, check, stop: () => abort.current?.abort(), edit: (text: string) => setWork((old) => ({ ...old, text })), clear: () => begin({ running: false }) };
}

export function WritePage() {
  const can = useCan();
  const { message } = App.useApp();
  const [address] = useSearchParams();
  const styles = useStyles();
  const models = useModels();
  const [mode, setMode] = useState<Mode>("rewrite");
  const [profile, setProfile] = useState<number | null>(Number(address.get("style")) || null);
  const [model, setModel] = useState<number | null>(null);
  const [whole, setWhole] = useState(true);
  const [text, setText] = useState("");
  const [wish, setWish] = useState("");
  const { work, start, check, stop, edit, clear } = useWriting();
  const result = useRef<HTMLDivElement>(null);

  const ready = styles.data?.filter((row) => row.approved) ?? [];
  const usable = models.data?.filter((row) => row.kind === "runtime" && row.is_present && (row.is_active || can("models.manage")));
  const standard = usable?.find((row) => row.is_default);
  const blocked = mode !== "check" && !!models.data && !standard && model === null;
  const run = (source: string, original: string | null = null, style = profile) => {
    if (mode === "check") void check({ text: source, profile: style, whole }, null);
    else void start({ mode: original === null ? mode : "rewrite", text: source, profile: style, whole, wish: mode === "rewrite" ? wish.trim() : "", model, original });
    if (window.innerWidth < 960) result.current?.scrollIntoView({ behavior: "smooth" });
  };
  const hint = HINT[mode];
  // The next round stays with the style that was found for the first one.
  const found = work.report?.profile.id ?? profile;

  return (
    <div className="stack">
      <PageHeader title="Write in style" note="Brings a text into the writing style of your organization, and checks that its facts survive" />
      {styles.data && !ready.length && (
        <Alert type="info" showIcon title={can("styles.manage") ? <>Approve a <Link to="/styles">writing style</Link> first</> : "No writing style has been approved yet"} />
      )}
      {blocked && <Alert type="info" showIcon title={can("models.manage") ? <>Choose a default model under <Link to="/models">Models</Link> first</> : "An administrator has to choose a default model first"} />}
      <div className="halves">
        <Card size="small">
          <div className="stack" style={{ gap: 12 }}>
            <Segmented<Mode>
              block
              value={mode}
              onChange={(next) => {
                setMode(next);
                clear();
              }}
              options={[
                { value: "rewrite", label: "Rewrite a text" },
                { value: "draft", label: "Write a new one" },
                { value: "check", label: "Only check" },
              ]}
            />
            <div className="toolbar">
              <Select
                allowClear
                style={{ minWidth: 220, flex: 1 }}
                aria-label="Writing style"
                placeholder="Find the style automatically"
                value={profile}
                onChange={(value) => setProfile(value ?? null)}
                options={ready.map((row) => ({ value: row.id, label: row.name }))}
              />
              {mode !== "check" && (
                <Select
                  allowClear
                  style={{ minWidth: 180, flex: 1 }}
                  aria-label="Model"
                  placeholder={standard ? `${standard.name} (default)` : "Model"}
                  value={model}
                  onChange={(value) => setModel(value ?? null)}
                  options={usable?.map((row) => ({ value: row.id, label: row.name }))}
                />
              )}
            </div>
            <Input.TextArea aria-label={hint.label} placeholder={hint.placeholder} value={text} maxLength={60000} autoSize={{ minRows: 12, maxRows: 24 }} onChange={(event) => setText(event.target.value)} />
            {mode === "rewrite" && <Input aria-label="Other wishes" placeholder="Other wishes, for example: Make it shorter (optional)" value={wish} maxLength={2000} onChange={(event) => setWish(event.target.value)} />}
            <div className="toolbar spread">
              <Checkbox checked={whole} onChange={(event) => setWhole(event.target.checked)}>
                {mode === "check" ? "This is a complete document" : "Make it a complete document"}
              </Checkbox>
              {work.running && !work.report ? (
                <Button onClick={stop}>Stop</Button>
              ) : (
                <Button type="primary" disabled={!text.trim() || blocked || !ready.length} onClick={() => run(text)}>
                  {hint.action}
                </Button>
              )}
            </div>
          </div>
        </Card>
        <Card size="small" ref={result}>
          <div className="stack" style={{ gap: 12 }} aria-live="polite" aria-busy={work.running}>
            {work.thinking && (
              <details>
                <summary>Reasoning</summary>
                <Typography.Text type="secondary" className="passage">
                  {work.thinking}
                </Typography.Text>
              </details>
            )}
            {mode !== "check" && work.running && !work.report && (
              <>
                <Typography.Text type="secondary">{work.step || (work.text ? "Writing" : "Waiting for the first word. Loading a model can take a while.")}</Typography.Text>
                <div className="output">{work.text}</div>
              </>
            )}
            {mode !== "check" && !work.running && work.text && (
              <>
                <Input.TextArea id="result" aria-label="Result" value={work.text} autoSize={{ minRows: 10, maxRows: 24 }} onChange={(event) => edit(event.target.value)} />
                <div className="toolbar">
                  <Button
                    type="primary"
                    onClick={() =>
                      copy(work.text, document.querySelector("#result")).then(
                        () => message.success("Copied"),
                        () => message.error("The browser did not allow copying. Select the text and copy it."),
                      )
                    }
                  >
                    Copy
                  </Button>
                  <Button onClick={() => void check({ text: work.text, profile: found, whole }, work.original, { before: work.before })}>Check again</Button>
                  <Button disabled={blocked} onClick={() => run(work.text, work.original, found)}>
                    Improve again
                  </Button>
                </div>
              </>
            )}
            {work.error && <Alert type="error" showIcon title={work.error} />}
            {work.notices.map((notice) => (
              <Alert key={notice} type="warning" showIcon title={notice} />
            ))}
            {work.report && <Report report={work.report} before={work.before} />}
            {!work.running && !work.text && !work.error && <Empty image={null} description="The result appears here, with what follows the style and what does not." />}
          </div>
        </Card>
      </div>
    </div>
  );
}
