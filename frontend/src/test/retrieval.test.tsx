import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App as AntApp } from "antd";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import type { ChatMessage, ConversationDetail, Source } from "../api/retrieval";
import { AnswerText } from "../components/answer";
import { Highlighted } from "../pages/Search";

const source: Source = {
  number: 1,
  document: 7,
  title: "Travel policy",
  reference: "HR/9",
  date: "2026-04-01",
  version: 2,
  section: "Allowance",
  pages: "Page 3",
  position: 12,
  passage: "The allowance is 1200 rupees.",
  text: "Intro.\nThe allowance is 1200 rupees.\nEnd.",
  via: "",
  superseded_by: null,
};
const message = (values: Partial<ChatMessage>): ChatMessage => ({
  id: 1,
  role: "assistant",
  content: "",
  status: "done",
  error: "",
  intent: "lookup",
  sources: [],
  check_result: {},
  notices: [],
  model_name: "m:1",
  model_version: 1,
  created_at: "2026-01-01T00:00:00Z",
  ...values,
});

let answers: Record<string, unknown>;
let calls: { method: string; url: string; body?: Record<string, unknown> }[];
let push: (event: object) => void;
let end: () => void;

beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  calls = [];
  const conversation: ConversationDetail = { id: 5, title: "What is the allowance?", options: {}, updated_at: "2026-01-01T00:00:00Z", messages: [] };
  answers = {
    "/auth/me/": { id: 1, username: "asha", role: "user", department: 4, capabilities: ["dashboard.view", "models.use", "documents.view", "knowledge.view"] },
    "/models/": [{ id: 3, name: "m:1", kind: "runtime", is_present: true, is_active: true, is_default: true }],
    "/knowledge-bases/": [{ id: 2, name: "Policies" }],
    "/document-categories/": [],
    "/documents/": { count: 0, results: [] },
    "/conversations/": { count: 0, results: [] },
    "/conversations/5/": conversation,
  };
  vi.stubGlobal("WebSocket", class { close() {} });
  vi.stubGlobal("fetch", async (address: string, init: RequestInit) => {
    const url = address.replace("/api/v1", "");
    calls.push({ method: init.method!, url, body: typeof init.body === "string" ? JSON.parse(init.body) : undefined });
    if (url.endsWith("/ask/")) {
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          push = (event) => controller.enqueue(new TextEncoder().encode(`${JSON.stringify(event)}\n`));
          end = () => controller.close();
          init.signal!.addEventListener("abort", () => controller.error(new DOMException("stopped", "AbortError")));
        },
      });
      return new Response(stream);
    }
    if (url === "/conversations/" && init.method === "POST") return new Response(JSON.stringify(conversation), { status: 201 });
    const answer = answers[url.split("?")[0]!];
    return new Response(JSON.stringify(answer ?? { detail: "missing" }), { status: answer ? 200 : 404 });
  });
});

function open(path: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <AntApp>
          <App />
        </AntApp>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const conversation = () => answers["/conversations/5/"] as ConversationDetail;
const question = message({ id: 8, role: "user", content: "What is the allowance?" });

test("asks a question, shows the answer as it arrives, and opens its source", async () => {
  open("/chat?knowledge_base=2");
  await userEvent.type(await screen.findByLabelText("Your question"), "What is the allowance?");
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));
  await waitFor(() => expect(calls.some((call) => call.url === "/conversations/5/ask/")).toBe(true));
  expect(calls.find((call) => call.url.endsWith("/ask/"))!.body).toMatchObject({ content: "What is the allowance?", mode: "documents", knowledge_bases: [2] });
  push({ type: "start", message: 9 });
  push({ type: "step", text: "Searching the documents" });
  await screen.findByText("Searching the documents…");
  push({ type: "sources", sources: [source] });
  push({ type: "token", text: "It is 1200 " });
  await screen.findByText("It is 1200");
  push({ type: "token", text: "rupees [1]." });
  // The server stores the checked text, which replaces the live one.
  const check = { status: "partly" as const, cited: [1], issues: [{ kind: "outdated" as const, sentence: "", detail: "1" }] };
  conversation().messages = [question, message({ id: 9, content: "It is **1200** rupees [1].", sources: [source], check_result: check })];
  push({ type: "final" });
  end();
  await screen.findByText("Source 1 has been replaced by a newer document");
  expect(screen.getAllByText("What is the allowance?")).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "Show source 1" }));
  const drawer = await screen.findByRole("dialog");
  within(drawer).getByText("The allowance is 1200 rupees.", { selector: "mark" });
  expect(within(drawer).getByRole("link", { name: "Open in the document" }).getAttribute("href")).toBe("/documents/7?version=2&position=12");
});

test("stops an answer and keeps what was written", async () => {
  open("/chat");
  await userEvent.type(await screen.findByLabelText("Your question"), "What is the allowance?{Enter}");
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/ask/"))).toBe(true));
  push({ type: "token", text: "It is" });
  await screen.findByText("It is");
  conversation().messages = [question, message({ id: 9, content: "It is", status: "stopped" })];
  await userEvent.click(screen.getByRole("button", { name: "Stop" }));
  await screen.findByText("Stopped before the end.");
  await screen.findByRole("button", { name: "Ask" });
});

test("a source that is no longer shared shows only its number", async () => {
  conversation().messages = [question, message({ id: 9, content: "It is 1200 rupees [1].", sources: [{ number: 1, hidden: true }], check_result: { status: "supported", cited: [1] } })];
  open("/chat/5");
  expect(((await screen.findByRole("button", { name: /No longer shared with you/ })) as HTMLButtonElement).disabled).toBe(true);
  screen.getByText("Matches its sources");
});

test("an answer can't load or open anything from outside", () => {
  const { container } = render(<AnswerText text={'See [here](https://example.com) ![x](https://example.com/a.png) <img src="https://example.com/b.png"> [2].'} onSource={() => undefined} />);
  expect(container.querySelectorAll("a, img")).toHaveLength(0);
  screen.getByRole("button", { name: "Show source 2" });
  expect(container.textContent).toContain("here");
});

test("searches from the address, and marks the words of the question", async () => {
  answers["/search/"] = {
    queries: [],
    searched_documents: 1,
    notices: [],
    ms: 5,
    hits: [{ passage: 1, document: 7, title: "Travel policy", reference: "", category: null, document_date: null, version: 2, text: "All allowances are paid monthly.", section: ["Pay"], page: 3, page_end: 3, page_kind: "page", position: 12, found_by: ["meaning", "words"], via: "", is_relevant: true, superseded_by: { id: 9, title: "Newer policy", reference: "" } }],
  };
  open("/search?q=allowance&knowledge_base=2");
  const link = await screen.findByRole("link", { name: "Travel policy" });
  expect(link.getAttribute("href")).toBe("/documents/7?version=2&position=12");
  screen.getByText("allowances", { selector: "mark" });
  screen.getByRole("link", { name: "Newer policy" });
  expect(calls.find((call) => call.url === "/search/")!.body).toMatchObject({ query: "allowance", knowledge_bases: [2], connections: false });
});

test("highlighting leaves other words and special characters alone", () => {
  const { container } = render(<Highlighted text="The testing (test) of C++ contests" query="how is the test (C++" />);
  expect([...container.querySelectorAll("mark")].map((mark) => mark.textContent)).toEqual(["testing", "test"]);
});
