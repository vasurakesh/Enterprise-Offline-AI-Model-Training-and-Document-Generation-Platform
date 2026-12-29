import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App as AntApp } from "antd";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import type { Me } from "../api/types";

const user: Me = {
  id: 1,
  username: "asha",
  first_name: "",
  last_name: "",
  email: "",
  role: "user",
  role_name: "Normal User",
  department: null,
  department_name: null,
  is_active: true,
  must_change_password: false,
  last_login: null,
  capabilities: ["dashboard.view", "models.view", "models.use"],
};

type Answer = [status: number, body: unknown];
let answers: Record<string, Answer>;
const calls: { method: string; path: string; body: unknown }[] = [];

beforeEach(() => {
  calls.length = 0;
  answers = {
    "GET /auth/me/": [200, user],
    "GET /auth/csrf/": [204, null],
    "GET /models/": [200, []],
    "GET /dashboard/": [200, { default_model: null, activity: [], planned: [] }],
  };
  vi.stubGlobal("WebSocket", class { close() {} });
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = url.replace("/api/v1", "").split("?")[0]!;
    calls.push({ method: init.method!, path, body: init.body && JSON.parse(init.body as string) });
    const [status, body] = answers[`${init.method} ${path}`] ?? [404, { detail: `No answer for ${path}` }];
    return new Response(status === 204 ? null : JSON.stringify(body), { status });
  });
});

function open(path = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AntApp>
          <App />
        </AntApp>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

test("signs in and shows server errors", async () => {
  answers["GET /auth/me/"] = [401, { detail: "Sign in" }];
  answers["POST /auth/login/"] = [400, { detail: "Wrong username or password." }];
  open();
  await userEvent.type(await screen.findByLabelText("Username"), "asha");
  await userEvent.type(screen.getByLabelText("Password"), "wrong");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByText("Wrong username or password.");
  answers["POST /auth/login/"] = [200, user];
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByText("Welcome, asha");
});

test("a temporary password must be replaced first", async () => {
  answers["GET /auth/me/"] = [200, { ...user, must_change_password: true }];
  open("/models");
  await screen.findByText("Choose your own password");
  expect(calls.some((call) => call.path === "/models/")).toBe(false);
});

test("ordinary users don't see administrator pages", async () => {
  open("/users");
  await screen.findByText("You don't have access to this page");
  expect(screen.queryByText("Audit log")).toBeNull();
  expect(calls.some((call) => call.path === "/users/")).toBe(false);
});

const model = {
  id: 7,
  name: "base:latest",
  description: "",
  kind: "runtime",
  origin: "discovered",
  parent: null,
  parent_name: null,
  architecture: "llama",
  parameter_size: "1B",
  quantization: "Q4_K_M",
  context_length: 8192,
  size_bytes: 1000,
  is_active: false,
  is_default: false,
  is_training_base: false,
  is_present: true,
  version: 1,
  details: {},
  created_by: null,
  created_at: "2026-01-01T00:00:00Z",
  compatibility: {
    inference: { status: "ready", summary: "Ready.", steps: [] },
    training: { status: "needs_checkpoint", summary: "Quantized.", steps: ["Get the original"] },
  },
  current_version: { id: 1, number: 1, system_prompt: "Be brief.", parameters: { temperature: 0.7 } },
  derived: [],
  weights_exportable: true,
  matching_checkpoints: [],
};

test("deleting a model needs its exact name", async () => {
  answers["GET /auth/me/"] = [200, { ...user, capabilities: [...user.capabilities, "models.manage", "models.delete"] }];
  answers["GET /models/7/"] = [200, model];
  answers["POST /models/7/delete/"] = [204, null];
  open("/models/7");
  await userEvent.click(await screen.findByRole("button", { name: "More actions" }));
  await userEvent.click(await screen.findByText("Delete"));
  const confirm = (await screen.findByText("Delete model")).closest("button")!;
  await userEvent.type(screen.getByLabelText("Model name"), "base");
  expect(confirm).toHaveProperty("disabled", true);
  await userEvent.type(screen.getByLabelText("Model name"), ":latest");
  expect(confirm).toHaveProperty("disabled", false);
  await userEvent.click(confirm);
  await waitFor(() =>
    expect(calls).toContainEqual({ method: "POST", path: "/models/7/delete/", body: { confirm_name: "base:latest" } }),
  );
});

test("saving settings sends only the parameters that are set", async () => {
  answers["GET /auth/me/"] = [200, { ...user, capabilities: [...user.capabilities, "models.manage"] }];
  answers["GET /models/7/"] = [200, model];
  answers["POST /models/7/versions/"] = [201, {}];
  open("/models/7");
  await userEvent.click(await screen.findByRole("tab", { name: "Settings" }));
  await userEvent.type(await screen.findByLabelText("Top K"), "5");
  await userEvent.click(screen.getByRole("button", { name: "Save as version 2" }));
  await waitFor(() =>
    expect(calls.find((call) => call.path === "/models/7/versions/")?.body).toEqual({
      system_prompt: "Be brief.",
      parameters: { temperature: 0.7, top_k: 5 },
      note: "",
    }),
  );
});
