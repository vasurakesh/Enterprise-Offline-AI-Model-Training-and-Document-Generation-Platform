import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App as AntApp } from "antd";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import type { DocumentDetail, DocumentOptions, DocumentRow } from "../api/types";
import { applyEvent } from "../live";
import { toItems } from "../pages/DocumentUpload";

const options: DocumentOptions = {
  departments: [{ id: 4, name: "HR" }],
  own_departments: [4],
  visibilities: ["private", "department"],
  can_share: false,
  knowledge_bases: [],
  extensions: [".pdf", ".txt"],
  max_bytes: 100,
};
const row = {
  id: 7,
  title: "Pump approval",
  tags: ["pump"],
  reference: "AB/12",
  category: 1,
  category_name: "Official letter",
  category_confidence: 0.5,
  visibility: "department",
  department: 4,
  department_name: "HR",
  owner: "asha",
  can_edit: true,
  current: 1,
  created_at: "2026-01-01T00:00:00Z",
  latest: { number: 1, filename: "a.pdf", format: "pdf", format_label: "PDF", size_bytes: 9, status: "processing", step: "Reading", progress: 20, error: "", page_count: 2, page_kind: "page", ocr_pages: 0 },
} as unknown as DocumentRow;

let answers: Record<string, unknown>;
let calls: { method: string; url: string; body?: string }[];
let client: QueryClient;

beforeEach(() => {
  calls = [];
  answers = {
    "/auth/me/": { id: 1, username: "asha", role: "user", department: 4, capabilities: ["dashboard.view", "documents.view", "documents.upload", "knowledge.view"] },
    "/documents/options/": options,
    "/document-categories/": [{ id: 1, name: "Official letter", phrases: [], document_count: 1 }],
    "/knowledge-bases/": [],
    "/documents/": { count: 1, results: [row] },
  };
  vi.stubGlobal("WebSocket", class { close() {} });
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    calls.push({ method: init.method!, url: url.replace("/api/v1", ""), body: typeof init.body === "string" ? init.body : undefined });
    const answer = answers[url.replace("/api/v1", "").split("?")[0]!];
    if (answer instanceof Response) return answer.clone();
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

const file = (name: string, size = 10) => new File(["x".repeat(size)], name);

test("computer-made files are left out and refused files say why", () => {
  const items = toItems([file(".DS_Store"), file("~$a.docx"), file("a.PDF"), file("b.exe"), file("c.txt", 0), file("d.txt", 101)], options, 5);
  expect(items.map((item) => [item.key, item.path, item.state])).toEqual([
    [5, "a.PDF", "waiting"],
    [6, "b.exe", "failed"],
    [7, "c.txt", "failed"],
    [8, "d.txt", "failed"],
  ]);
  expect(items[1]!.note).toContain(".exe");
});

test("the list applies filters from the address and shows live progress", async () => {
  open("/documents?search=pump&status=busy");
  await screen.findByRole("link", { name: "Pump approval" });
  expect(calls.some((call) => call.url === "/documents/?page=1&search=pump&status=busy")).toBe(true);
  applyEvent(client, { type: "document", data: { id: 7, version: 1, status: "processing", step: "Reading page 2 of 2", progress: 60 } });
  await screen.findByText("Reading page 2 of 2");
  const before = calls.length;
  applyEvent(client, { type: "document", data: { id: 7, version: 1, status: "ready", step: "", progress: 100 } });
  await screen.findByText("Ready");
  // The finished document is loaded again, to show its category and page count.
  await waitFor(() => expect(calls.length).toBeGreaterThan(before), { timeout: 3000 });
});

test("uploads a file and offers to keep a duplicate", async () => {
  answers["/document-uploads/"] = { id: "u1", received: 0 };
  answers["/document-uploads/u1/chunk/"] = { id: "u1", received: 10 };
  open("/documents/upload");
  await screen.findByRole("button", { name: /Choose files/ });
  answers["/documents/"] = new Response(JSON.stringify({ detail: "Already here", duplicate: { id: "7", title: "Pump approval" } }), { status: 409 });
  const input = document.querySelectorAll<HTMLInputElement>('input[type="file"]')[1]!;
  await userEvent.upload(input, file("a.pdf"));
  await userEvent.click(await screen.findByRole("button", { name: "Upload 1 file" }));
  const again = await screen.findByRole("button", { name: "Upload anyway" });
  answers["/documents/"] = { ...row, id: 8 } satisfies Partial<DocumentDetail>;
  await userEvent.click(again);
  await screen.findByRole("link", { name: "Uploaded" });
  const bodies = calls.filter((call) => call.method === "POST" && call.url === "/documents/").map((call) => JSON.parse(call.body!) as Record<string, unknown>);
  expect(bodies.map((body) => body.allow_duplicate)).toEqual([false, true]);
  expect(bodies[0]).toMatchObject({ visibility: "department", department: 4, category: null, shared_departments: [] });
});

test("a document that is not shared with the user looks like one that does not exist", async () => {
  open("/documents/99");
  await screen.findByText(/does not exist, or you don't have access/);
});
