import { DeleteOutlined, EditOutlined, HistoryOutlined, MoreOutlined, PlusOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Card, Checkbox, Drawer, Dropdown, Empty, Grid, Input, Modal, Segmented, Select, Skeleton, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link, NavLink, useNavigate, useParams, useSearchParams } from "react-router";
import { api } from "../api/client";
import { useAction, useCan, useDocument, useDocuments, useKnowledgeBases, useModels } from "../api/hooks";
import { ask, useConversation, useConversations, type AskOptions, type ChatMessage, type Conversation, type Source } from "../api/retrieval";
import { Answer, AnswerText, SourceDetail, SourceList } from "../components/answer";
import { LoadError } from "../components/common";

interface Live {
  conversation: number | null;
  question: string;
  step: string;
  text: string;
  thinking: string;
  sources: Source[];
  error: string;
  running: boolean;
}

const START: AskOptions = { mode: "documents", thorough: false, model: null, knowledge_bases: [], documents: [] };
const EXAMPLES = ["Which rules apply to official travel?", "What was decided in the last meeting?", "How do the two policies differ?"];

/** Asks questions and keeps the answer while it is written. Leaving the page stops it. */
function useAsk(onCreated: (id: number) => void) {
  const [live, setLive] = useState<Live | null>(null);
  const abort = useRef<AbortController>(null);
  const client = useQueryClient();
  useEffect(() => () => abort.current?.abort(), []);

  async function start(conversation: number | null, question: string, options: AskOptions) {
    const controller = (abort.current = new AbortController());
    const update = (change: (old: Live) => Partial<Live>) => {
      if (abort.current === controller) setLive((old) => old && { ...old, ...change(old) });
    };
    setLive({ conversation, question, step: "", text: "", thinking: "", sources: [], error: "", running: true });
    let id = conversation;
    let failure = "";
    try {
      if (id === null) {
        id = (await api.post<Conversation>("/conversations/", {})).id;
        controller.signal.throwIfAborted();
        update(() => ({ conversation: id }));
        onCreated(id);
      }
      for await (const event of ask(id, { ...options, content: question }, controller.signal)) {
        if (event.type === "step") update(() => ({ step: event.text }));
        else if (event.type === "sources") update(() => ({ sources: event.sources }));
        else if (event.type === "token") update((old) => ({ text: old.text + event.text }));
        else if (event.type === "thinking") update((old) => ({ thinking: old.thinking + event.text }));
      }
    } catch (error) {
      if (!controller.signal.aborted) failure = (error as Error).message;
    }
    // The stored answer, with its citations checked, takes the place of the live one.
    await Promise.all([client.invalidateQueries({ queryKey: ["conversation", id] }), client.invalidateQueries({ queryKey: ["conversations"] })]);
    void client.invalidateQueries({ queryKey: ["dashboard"] });
    if (abort.current !== controller) return;
    if (failure) update(() => ({ error: failure, running: false }));
    else setLive(null);
  }
  const stop = () => abort.current?.abort();
  const clear = () => {
    stop();
    abort.current = null;
    setLive(null);
  };
  return { live, start, stop, clear };
}

export function ChatPage() {
  const params = useParams();
  const id = params.id ? Number(params.id) : null;
  const navigate = useNavigate();
  const [address] = useSearchParams();
  const wide = Grid.useBreakpoint().lg ?? true;
  const [history, setHistory] = useState(false);
  const [opened, setOpened] = useState<{ sources: ChatMessage["sources"]; number: number } | null>(null);
  const conversation = useConversation(id);
  const { live, start, stop, clear } = useAsk((created) => navigate(`/chat/${created}`, { replace: true }));
  // A new conversation gets its number a moment before the address shows it.
  const shown = live && (id === null || live.conversation === id) ? live : null;
  const stored = conversation.data;

  // A page that links here can choose what the questions are about.
  const first = (name: string) => address.getAll(name).map(Number);
  const [options, setOptions] = useState<AskOptions>({ ...START, knowledge_bases: first("knowledge_base"), documents: first("document") });
  const loaded = useRef<number | null>(null);
  const before = useRef(id);
  useEffect(() => {
    // Opening another conversation stops the answer of this one, and brings back its choices.
    if (before.current !== id && live && live.conversation !== id) clear();
    before.current = id;
    if (id === null) loaded.current = null;
    else if (stored && loaded.current !== id) {
      loaded.current = id;
      if (stored.messages.length) setOptions({ ...START, ...stored.options });
    }
  });

  const bottom = useRef<HTMLDivElement>(null);
  const messages = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  useEffect(() => {
    if (follow.current) bottom.current?.scrollIntoView({ block: "end" });
  }, [live, stored]);

  const list = (
    <ConversationList
      current={id}
      onOpen={() => setHistory(false)}
      onNew={() => {
        clear();
        setHistory(false);
        setOptions((old) => ({ ...START, model: old.model }));
        navigate("/chat");
      }}
      onDeleted={(deleted) => deleted === id && navigate("/chat")}
    />
  );
  const send = (question: string) => {
    follow.current = true;
    void start(id, question, options);
  };
  // While the new answer is live, its question and its unfinished copy are already stored.
  const all = stored?.messages ?? [];
  let past = all;
  if (shown?.running) {
    const last = all.findLastIndex((message) => message.role === "user");
    if (all.at(-1)?.status === "running" && all[last]?.content === shown.question) past = all.slice(0, last);
  }

  return (
    <div className={wide ? "chat" : "chat narrow"}>
      {wide ? (
        <Card size="small" className="chat-list">
          {list}
        </Card>
      ) : (
        <Drawer open={history} onClose={() => setHistory(false)} placement="left" size={300} title="Conversations">
          {list}
        </Drawer>
      )}
      <div className="chat-main">
        {!wide && (
          <div className="toolbar spread" style={{ flexWrap: "nowrap" }}>
            <Typography.Text strong ellipsis>
              {stored && id ? stored.title : "New conversation"}
            </Typography.Text>
            <Button icon={<HistoryOutlined />} onClick={() => setHistory(true)}>
              Conversations
            </Button>
          </div>
        )}
        <div
          className="chat-messages"
          ref={messages}
          onScroll={() => {
            const box = messages.current!;
            follow.current = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
          }}
        >
          <LoadError error={id === null ? null : conversation.error} retry={() => void conversation.refetch()} />
          {id !== null && conversation.isPending && !shown && <Skeleton active />}
          {id === null && !shown && <Welcome onAsk={send} documents={options.mode === "documents"} />}
          {past.map((message) =>
            message.role === "user" ? (
              <div key={message.id} className="question">
                {message.content}
              </div>
            ) : (
              <Card key={message.id} size="small">
                <Answer message={message} onSource={(number) => setOpened({ sources: message.sources, number })} />
              </Card>
            ),
          )}
          {shown && (
            <>
              <div className="question">{shown.question}</div>
              <Card size="small">
                <div className="stack" style={{ gap: 8 }} aria-live="polite" aria-busy={shown.running}>
                  {shown.thinking && (
                    <details>
                      <summary>Reasoning</summary>
                      <Typography.Text type="secondary" className="passage">
                        {shown.thinking}
                      </Typography.Text>
                    </details>
                  )}
                  {shown.text && <AnswerText text={shown.text} onSource={shown.sources.length ? (number) => setOpened({ sources: shown.sources, number }) : undefined} />}
                  {shown.running && !shown.text && <Typography.Text type="secondary">{shown.step || "Waiting for the model"}…</Typography.Text>}
                  {shown.error && <Alert type="error" showIcon title={shown.error} />}
                  {shown.sources.length > 0 && <SourceList sources={shown.sources} cited={[]} onOpen={(number) => setOpened({ sources: shown.sources, number })} />}
                </div>
              </Card>
            </>
          )}
          <div ref={bottom} />
        </div>
        <Composer options={options} onOptions={setOptions} running={!!shown?.running} onSend={send} onStop={stop} />
      </div>
      <Drawer open={!!opened} onClose={() => setOpened(null)} size={wide ? 480 : "100%"} title={`Source ${opened?.number ?? ""}`}>
        {opened && opened.sources.some((item) => item.number === opened.number) && <SourceDetail source={opened.sources.find((item) => item.number === opened.number)!} />}
      </Drawer>
    </div>
  );
}

function Welcome({ documents, onAsk }: { documents: boolean; onAsk: (question: string) => void }) {
  return (
    <Empty
      style={{ margin: "auto" }}
      image={null}
      description={
        <div className="stack" style={{ alignItems: "center" }}>
          <Typography.Title level={4} style={{ margin: 0 }}>
            {documents ? "Ask your documents" : "Ask the model"}
          </Typography.Title>
          <Typography.Text type="secondary">
            {documents
              ? "Answers come only from documents you can open, and name their sources. If the documents don't say, neither does the answer."
              : "Answers come from what the model has learned, without sources. Don't rely on them for facts."}
          </Typography.Text>
          {documents && EXAMPLES.map((example) => <Button key={example} onClick={() => onAsk(example)}>{example}</Button>)}
        </div>
      }
    />
  );
}

function Composer(props: { options: AskOptions; onOptions: (options: AskOptions) => void; running: boolean; onSend: (question: string) => void; onStop: () => void }) {
  const { options, onOptions, running } = props;
  const [text, setText] = useState("");
  const can = useCan();
  const models = useModels();
  const usable = models.data?.filter((model) => model.kind === "runtime" && model.is_present && (model.is_active || can("models.manage")));
  const standard = usable?.find((model) => model.is_default);
  const change = (values: Partial<AskOptions>) => onOptions({ ...options, ...values });
  const blocked = models.data && !standard && options.model === null;
  const send = () => {
    if (!text.trim() || running || blocked) return;
    props.onSend(text.trim());
    setText("");
  };
  return (
    <Card size="small">
      <div className="stack" style={{ gap: 8 }}>
        {blocked && (
          <Alert type="info" showIcon title={can("models.manage") ? <>Choose a default model under <Link to="/models">Models</Link> first</> : "An administrator has to choose a default model first"} />
        )}
        <div className="toolbar">
          <Segmented<AskOptions["mode"]>
            value={options.mode}
            onChange={(mode) => change({ mode })}
            options={[
              { value: "documents", label: "From documents" },
              { value: "model", label: "Model only" },
            ]}
          />
          {options.mode === "documents" && <ScopeFields options={options} change={change} />}
          <Select
            allowClear
            style={{ minWidth: 180 }}
            aria-label="Model"
            placeholder={standard ? `${standard.name} (default)` : "Model"}
            value={options.model}
            onChange={(model) => change({ model: model ?? null })}
            options={usable?.map((model) => ({ value: model.id, label: model.name }))}
          />
        </div>
        <div className="toolbar" style={{ flexWrap: "nowrap", alignItems: "end" }}>
          <Input.TextArea
            aria-label="Your question"
            placeholder="Ask a question"
            value={text}
            maxLength={20000}
            autoSize={{ minRows: 1, maxRows: 8 }}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              // Enter also confirms a word in input methods for Hindi and other scripts.
              if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
              event.preventDefault();
              send();
            }}
          />
          {running ? (
            <Button onClick={props.onStop}>Stop</Button>
          ) : (
            <Button type="primary" disabled={!text.trim() || !!blocked} onClick={send}>
              Ask
            </Button>
          )}
        </div>
      </div>
    </Card>
  );
}

function ScopeFields({ options, change }: { options: AskOptions; change: (values: Partial<AskOptions>) => void }) {
  const bases = useKnowledgeBases();
  const [search, setSearch] = useState("");
  const found = useDocuments({ search, status: "ready" });
  const rows = found.data?.results ?? [];
  return (
    <>
      <Select
        mode="multiple"
        style={{ minWidth: 200 }}
        aria-label="Knowledge bases"
        placeholder="All knowledge bases"
        optionFilterProp="label"
        value={options.knowledge_bases}
        onChange={(knowledge_bases) => change({ knowledge_bases })}
        options={bases.data?.map((base) => ({ value: base.id, label: base.name }))}
      />
      <Select
        mode="multiple"
        style={{ minWidth: 180, maxWidth: 360 }}
        aria-label="Documents"
        placeholder="All documents"
        filterOption={false}
        onSearch={setSearch}
        value={options.documents}
        onChange={(documents) => change({ documents })}
        options={rows.map((row) => ({ value: row.id, label: row.title }))}
        labelRender={({ value, label }) => label ?? <DocumentTitle id={Number(value)} />}
      />
      <Checkbox checked={options.thorough} onChange={(event) => change({ thorough: event.target.checked })}>
        Search thoroughly (slower)
      </Checkbox>
    </>
  );
}

/** For a chosen document that is not among the current suggestions. */
function DocumentTitle({ id }: { id: number }) {
  const { data, error } = useDocument(id);
  return data?.title ?? (error ? "Not available" : "…");
}

function ConversationList(props: { current: number | null; onOpen: () => void; onNew: () => void; onDeleted: (id: number) => void }) {
  const query = useConversations();
  const { modal } = App.useApp();
  const [renaming, setRenaming] = useState<Conversation | null>(null);
  const remove = useAction((id: number) => api.delete(`/conversations/${id}/`).then(() => id), { refresh: ["conversations"], onSuccess: props.onDeleted });
  const rename = useAction(({ id, title }: Conversation) => api.patch(`/conversations/${id}/`, { title }), {
    refresh: ["conversations", "conversation"],
    onSuccess: () => setRenaming(null),
  });
  const rows = query.data?.pages.flatMap((page) => page.results) ?? [];
  return (
    <nav aria-label="Conversations" className="stack" style={{ gap: 4 }}>
      <Button block icon={<PlusOutlined />} onClick={props.onNew} style={{ marginBottom: 8 }}>
        New conversation
      </Button>
      <LoadError error={query.error} retry={() => void query.refetch()} />
      {query.isPending && <Skeleton active />}
      {query.data && !rows.length && <Typography.Text type="secondary">Your conversations appear here. Only you can see them.</Typography.Text>}
      {rows.map((row) => (
        <div key={row.id} className="toolbar" style={{ flexWrap: "nowrap", gap: 0 }}>
          <NavLink to={`/chat/${row.id}`} title={row.title} onClick={props.onOpen}>
            {row.title}
          </NavLink>
          <Dropdown
            trigger={["click"]}
            menu={{
              items: [
                { key: "rename", icon: <EditOutlined />, label: "Rename", onClick: () => setRenaming(row) },
                {
                  key: "delete",
                  icon: <DeleteOutlined />,
                  label: "Delete",
                  danger: true,
                  onClick: () =>
                    modal.confirm({
                      title: `Delete “${row.title}”?`,
                      content: "This can't be undone.",
                      okText: "Delete",
                      okButtonProps: { danger: true },
                      onOk: () => remove.mutateAsync(row.id).catch(() => undefined),
                    }),
                },
              ],
            }}
          >
            <Button type="text" size="small" icon={<MoreOutlined />} aria-label={`Actions for ${row.title}`} />
          </Dropdown>
        </div>
      ))}
      {query.hasNextPage && (
        <Button type="link" loading={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          Show older ones
        </Button>
      )}
      {renaming && (
        <Modal open title="Rename conversation" okText="Save" okButtonProps={{ disabled: !renaming.title.trim() }} confirmLoading={rename.isPending} onOk={() => rename.mutate(renaming)} onCancel={() => setRenaming(null)}>
          <Input value={renaming.title} maxLength={200} aria-label="Title" onChange={(event) => setRenaming({ ...renaming, title: event.target.value })} />
        </Modal>
      )}
    </nav>
  );
}
