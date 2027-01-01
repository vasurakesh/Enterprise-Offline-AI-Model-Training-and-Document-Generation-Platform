import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App as AntApp } from "antd";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import type { StyleProfileDetail, StyleReport, StyleRule, StyleVersion } from "../api/styles";
import { applyEvent } from "../live";

const profile: StyleProfileDetail = {
  id: 3,
  name: "Official letters",
  description: "",
  category: 1,
  category_name: "Letter",
  department: null,
  department_name: null,
  approved: 1,
  approved_at: "2026-01-01T00:00:00Z",
  draft: 2,
  document_count: 5,
  can_edit: true,
  analysis: "idle",
  analysis_progress: 100,
  analysis_error: "",
  unassigned: 2,
  restricted: 1,
};
const rule = (values: Partial<StyleRule>): StyleRule => ({
  id: 1,
  kind: "sign_off",
  label: "Closing words",
  group: "structure",
  value: ["Yours faithfully"],
  text: "Sign off with: “Yours faithfully”.",
  is_enabled: true,
  origin: "analysis",
  support: 4,
  measured: 5,
  examples: [{ document: 7, version: 1, position: 9, text: "Yours faithfully,", title: "Pump letter" }],
  ...values,
});
const version = (number: number, values: Partial<StyleVersion> = {}): StyleVersion => ({
  number,
  status: "approved",
  note: "",
  created_by: "root",
  created_at: "2026-01-01T00:00:00Z",
  approved_by: "root",
  approved_at: "2026-01-01T00:00:00Z",
  profile: 3,
  profile_name: "Official letters",
  rules: [rule({})],
  sources: [],
  figures: { documents: 5, sentence_length: 14.2 },
  notices: [],
  ...values,
});
const kinds = [
  { key: "sign_off", group: "structure", group_label: "Document structure", label: "Closing words", input: "list", checked: true, whole: true, ordered: false, options: [] },
  { key: "dates", group: "conventions", group_label: "Conventions", label: "Dates", input: "choice", checked: true, whole: false, ordered: false, options: [{ value: "dots", label: "12.03.2026" }] },
];
const report = (values: Partial<StyleReport>): StyleReport => ({
  profile: { id: 3, name: "Official letters", version: 1, reason: "Your choice" },
  score: 80,
  findings: [
    { rule: 1, kind: "sign_off", text: "Sign off with: “Yours faithfully”.", status: "failed", detail: "Missing" },
    { rule: 2, kind: "dates", text: "Write dates with dots.", status: "passed", detail: "" },
  ],
  terms: [],
  facts: { missing: [], added: [], open: [] },
  words: 40,
  sentences: 4,
  ...values,
});

let answers: Record<string, unknown>;
let calls: { method: string; url: string; body?: Record<string, unknown> }[];
let client: QueryClient;
let push: (event: object) => void;
let end: () => void;

beforeEach(() => {
  calls = [];
  answers = {
    "/auth/me/": { id: 1, username: "root", role: "ai_admin", department: null, capabilities: ["dashboard.view", "models.use", "models.manage", "documents.view", "documents.manage_all", "styles.view", "styles.manage"] },
    "/documents/options/": { departments: [], own_departments: [], visibilities: [], can_share: false },
    "/document-categories/": [{ id: 1, name: "Letter", phrases: [], document_count: 5 }],
    "/models/": [{ id: 9, name: "m:1", kind: "runtime", is_present: true, is_active: true, is_default: true }],
    "/style-profiles/": [profile],
    "/style-profiles/suggestions/": [{ id: 4, name: "Report", documents: 6 }],
    "/style-profiles/3/": profile,
    "/style-profiles/3/versions/1/": version(1),
    "/style-profiles/3/versions/2/": version(2, {
      status: "draft",
      approved_by: null,
      rules: [rule({ value: ["Regards"], text: "Sign off with: “Regards”." }), rule({ id: 2, kind: "dates", label: "Dates", group: "conventions", value: "dots", text: "Write dates with dots.", origin: "person", examples: [] })],
    }),
    "/style-rule-kinds/": kinds,
    "/style-rules/1/": {},
    "/style-profiles/3/versions/2/approve/": {},
    "/terms/": [],
    "/terms/suggestions/": [{ term: "pump set", abbreviation: "", avoid: ["pump-set"], documents: 4, uses: 9 }],
    "/style-check/": report({ facts: { missing: ["45,000"], added: [], open: [] } }),
  };
  vi.stubGlobal("WebSocket", class { close() {} });
  vi.stubGlobal("fetch", async (address: string, init: RequestInit) => {
    const url = address.replace("/api/v1", "");
    calls.push({ method: init.method!, url, body: typeof init.body === "string" ? JSON.parse(init.body) : undefined });
    if (url === "/write/") {
      return new Response(
        new ReadableStream<Uint8Array>({
          start(controller) {
            push = (event) => controller.enqueue(new TextEncoder().encode(`${JSON.stringify(event)}\n`));
            end = () => controller.close();
          },
        }),
      );
    }
    const answer = answers[url.split("?")[0]!];
    return new Response(JSON.stringify(answer ?? { detail: "missing" }), { status: answer ? 200 : 404 });
  });
});

function open(path: string) {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AntApp>
          <App />
        </AntApp>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
const sent = (method: string, url: string) => calls.find((call) => call.method === method && call.url === url)?.body;

test("lists the styles and offers to learn one from a category", async () => {
  open("/styles");
  await screen.findByText("Official letters");
  expect(screen.getByText("Version 1 in use")).toBeDefined();
  expect(screen.getByText("Draft to review")).toBeDefined();
  await userEvent.click(await screen.findByRole("button", { name: "Report (6)" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByLabelText<HTMLInputElement>("Name").value).toBe("Report");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  await waitFor(() => expect(sent("POST", "/style-profiles/")).toMatchObject({ name: "Report", category: 4, department: null, use_category: true }));
});

test("shows the draft with its evidence, and approves it", async () => {
  open("/styles/3");
  await screen.findByText("Sign off with: “Regards”.");
  expect(screen.getByText("4 of 5 documents")).toBeDefined();
  expect(screen.getByRole("link", { name: "Pump letter" }).getAttribute("href")).toBe("/documents/7?version=1&position=9");
  expect(screen.getByText(/1 of the documents can't be opened by everyone/)).toBeDefined();
  // Only rules that a person wrote can be deleted. The others are turned off.
  expect(screen.queryByRole("button", { name: "Delete Closing words" })).toBeNull();
  expect(screen.getByRole("button", { name: "Delete Dates" })).toBeDefined();
  await userEvent.click(screen.getByRole("switch", { name: "Use the rule Closing words" }));
  await waitFor(() => expect(sent("PATCH", "/style-rules/1/")).toEqual({ is_enabled: false }));
  await userEvent.click(screen.getByRole("button", { name: "Approve" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText("Note"), "Checked");
  await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
  await waitFor(() => expect(sent("POST", "/style-profiles/3/versions/2/approve/")).toEqual({ note: "Checked" }));
});

test("people who only write see the approved rules without controls", async () => {
  (answers["/auth/me/"] as { capabilities: string[] }).capabilities = ["dashboard.view", "models.use", "styles.view"];
  answers["/style-profiles/3/"] = { ...profile, can_edit: false, draft: null };
  open("/styles/3");
  await screen.findByText("Sign off with: “Yours faithfully”.");
  expect(screen.queryByRole("switch")).toBeNull();
  expect(screen.queryByRole("tab")).toBeNull();
  expect(screen.getByText("Write in this style")).toBeDefined();
});

test("progress of an analysis arrives live", async () => {
  open("/styles/3");
  await screen.findByText("Sign off with: “Regards”.");
  applyEvent(client, { type: "style_profile", data: { id: 3, analysis: "running", analysis_progress: 42 } });
  await screen.findByText("Reading the documents and looking for what they have in common");
  expect(screen.getByText("42%")).toBeDefined();
  applyEvent(client, { type: "style_profile", data: { id: 3, analysis: "idle", analysis_progress: 100 } });
  await waitFor(() => expect(screen.queryByText("42%")).toBeNull());
});

test("compares two versions and shows only what differs", async () => {
  answers["/style-profiles/3/versions/2/"] = version(2, { rules: [rule({}), rule({ id: 2, kind: "dates", value: "dots", text: "Write dates with dots." })] });
  open("/styles/compare?a=3:1&b=3:2");
  await screen.findByText("Write dates with dots.");
  expect(screen.getByText("No rule")).toBeDefined();
  expect(screen.queryByText("Sign off with: “Yours faithfully”.")).toBeNull();
  await userEvent.click(screen.getByRole("checkbox"));
  expect(screen.getAllByText("Sign off with: “Yours faithfully”.")).toHaveLength(2);
});

test("approves a term that was found in documents", async () => {
  open("/terms");
  await userEvent.click(await screen.findByRole("tab", { name: "Found in documents" }));
  await userEvent.click(await screen.findByRole("button", { name: "Approve pump set" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  await waitFor(() => expect(sent("POST", "/terms/")).toMatchObject({ term: "pump set", avoid: ["pump-set"], status: "approved", department: null }));
});

test("rewrites a text, reports facts, and compares later rounds with the first text", async () => {
  open("/write?style=3");
  await userEvent.type(await screen.findByLabelText("Your text"), "Costs 45,000.");
  await userEvent.click(await screen.findByRole("button", { name: "Rewrite" }));
  await waitFor(() => expect(sent("POST", "/write/")).toMatchObject({ mode: "rewrite", text: "Costs 45,000.", profile: 3, whole: true, original: null }));
  push({ type: "profile", profile: report({}).profile, model: "m:1" });
  push({ type: "token", text: "The cost is" });
  await screen.findByText("The cost is");
  push({ type: "final", text: "The cost is high.", report: report({ facts: { missing: ["45,000"], added: ["9"], open: ["[date]"] } }), before: 20, notices: [] });
  end();
  await screen.findByText("80% of the checked rules are followed");
  expect(screen.getByText(/The original text: 20%/)).toBeDefined();
  expect(screen.getByText("Facts differ from your text. Check them.")).toBeDefined();
  expect(screen.getByText("45,000")).toBeDefined();
  expect(screen.getByText("[date]")).toBeDefined();
  expect(screen.getByText("Missing")).toBeDefined();

  await userEvent.type(screen.getByLabelText("Result"), " Now 45,000.");
  calls = [];
  await userEvent.click(screen.getByRole("button", { name: "Check again" }));
  await waitFor(() => expect(sent("POST", "/style-check/")).toMatchObject({ text: "The cost is high. Now 45,000.", original: "Costs 45,000.", profile: 3 }));
  await userEvent.click(await screen.findByRole("button", { name: "Improve again" }));
  await waitFor(() => expect(sent("POST", "/write/")).toMatchObject({ mode: "rewrite", text: "The cost is high. Now 45,000.", original: "Costs 45,000." }));
  end();
});

test("checks a text without a model", async () => {
  answers["/models/"] = [];
  open("/write");
  await userEvent.click(await screen.findByText("Only check"));
  await userEvent.type(screen.getByLabelText("Your text"), "Hello");
  await userEvent.click(screen.getByRole("button", { name: "Check" }));
  await screen.findByText("80% of the checked rules are followed");
  expect(sent("POST", "/style-check/")).toMatchObject({ text: "Hello", profile: null, whole: true });
  expect(screen.queryByLabelText("Result")).toBeNull();
});
