// Drives writing styles, terminology and writing in a running installation, in a real browser.
//   cd backend && uv run python -m tests.style_samples ../samples/style && cd ..
//   BASE_URL=http://localhost:8080 ADMIN_PASSWORD=... SAMPLES=samples/style node e2e/styles.mjs
// It needs at least one model in Ollama; MODEL names the one to use. How well a text is written depends on
// the model, so the steps marked with "model" check the report and not the wording.
// It creates users, documents and styles, so run it against a test installation, never a live one.
import { createRequire } from "node:module";
import assert from "node:assert/strict";
import { mkdtempSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
const { chromium } = createRequire(import.meta.url)("playwright");

const { BASE_URL = "http://localhost:8080", ADMIN_PASSWORD, NEW_PASSWORD = "Smoke-Test-Phrase-1", SAMPLES = "samples/style", MODEL, SHOTS } = process.env;
const run = Date.now().toString(36);
const work = mkdtempSync(join(tmpdir(), "styles-"));
const browser = await chromium.launch();
const problems = [];
const INFORMAL =
  "Hi, got your note from 3 June 2026 about the valve at Hilltop. We've looked at it and it's fine by us, so go ahead. " +
  "You'll have to get it done by 15 August 2026 and it can't cost more than Rs. 45,000. Send the old valve back to the store when you're done. " +
  "Let us know if there's a problem.";

async function newPage() {
  const context = await browser.newContext({ viewport: { width: 1360, height: 900 }, deviceScaleFactor: 2, ignoreHTTPSErrors: true });
  const page = await context.newPage();
  page.on("pageerror", (error) => problems.push(`page error: ${error.message}`));
  page.on("console", (message) => message.type() === "error" && problems.push(`console: ${message.text()}`));
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (!["blob:", "data:"].includes(url.protocol) && url.host !== new URL(BASE_URL).host) problems.push(`left the server: ${url}`);
  });
  page.setDefaultTimeout(20000);
  return page;
}
const shot = (page, name, options = {}) => SHOTS && page.screenshot({ path: join(SHOTS, `${name}.png`), ...options });
async function step(name, action) {
  const started = Date.now();
  await action();
  console.log(`ok  ${name} (${((Date.now() - started) / 1000).toFixed(1)} s)`);
}
async function signIn(page, username, first, later) {
  await page.goto(BASE_URL);
  for (const password of [first, later]) {
    await page.getByLabel("Username").fill(username);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in" }).click();
    const temporary = page.getByText("Choose your own password");
    const wrong = page.getByText("Wrong username or password.");
    await temporary.or(wrong).or(page.getByText(/^Welcome/)).first().waitFor();
    if (await wrong.isVisible()) continue; // an earlier run has changed it
    if (await temporary.isVisible()) {
      await page.getByLabel("Current password").fill(first);
      await page.getByLabel("New password", { exact: true }).fill(later);
      await page.getByLabel("Repeat the new password").fill(later);
      await page.getByRole("button", { name: "Change password" }).click();
      await page.getByText(/^Welcome/).waitFor();
    }
    break;
  }
  problems.length = 0; // the browser logs the expected 401 before sign-in
}
async function call(page, method, path, body) {
  return page.evaluate(
    async ([method, path, body]) => {
      const token = /csrftoken=([^;]+)/.exec(document.cookie)?.[1] ?? "";
      const response = await fetch(`/api/v1${path}`, {
        method,
        headers: { "Content-Type": "application/json", "X-CSRFToken": token },
        body: body && JSON.stringify(body),
      });
      return { status: response.status, body: response.status === 204 ? null : await response.json().catch(() => null) };
    },
    [method, path, body],
  );
}
async function until(page, what, check, seconds = 120) {
  for (let wait = 0; wait < seconds; wait++) {
    const result = await check();
    if (result) return result;
    await page.waitForTimeout(1000);
  }
  throw new Error(`Waited ${seconds} s: ${what}`);
}
const analyzed = (page, id) => until(page, "the analysis", async () => (await call(page, "GET", `/style-profiles/${id}/`)).body.analysis === "idle");

try {
  const page = await newPage();
  await step("signs in and has a default model", async () => {
    await signIn(page, "admin", ADMIN_PASSWORD, NEW_PASSWORD);
    await until(page, "a healthy platform", async () => (await call(page, "GET", "/health/")).body.healthy, 60);
    await call(page, "POST", "/models/sync/");
    const models = (await call(page, "GET", "/models/")).body.filter((model) => model.kind === "runtime" && model.is_present);
    const model = models.find((item) => item.name === MODEL) ?? models.find((item) => item.is_default) ?? models[0];
    assert.ok(model, "Ollama has no model");
    await call(page, "POST", `/models/${model.id}/active/`, { value: true });
    assert.equal((await call(page, "POST", `/models/${model.id}/default/`)).status, 200);
    problems.length = 0;
  });
  await step("reads the sample letters, reports and minutes", async () => {
    const files = readdirSync(SAMPLES).filter((name) => name.endsWith(".docx"));
    const have = new Set();
    for (const kind of ["letter", "report", "minutes"]) for (const row of (await call(page, "GET", `/documents/?search=${kind}-`)).body.results) have.add(row.title);
    const missing = files.filter((name) => !have.has(name.replace(".docx", "")));
    if (missing.length) {
      await page.goto(`${BASE_URL}/documents/upload`);
      await page.getByLabel("Who can see it", { exact: true }).click();
      await page.locator(".ant-select-dropdown:visible").getByText("Whole organization", { exact: true }).click();
      await page.locator('input[type="file"]').nth(1).setInputFiles(missing.map((name) => resolve(SAMPLES, name)));
      await page.getByRole("button", { name: `Upload ${missing.length} ` }).click();
      await page.getByRole("link", { name: "Uploaded", exact: true }).nth(missing.length - 1).waitFor({ timeout: 60000 });
    }
    await until(page, "the documents", async () => !(await call(page, "GET", "/documents/?status=busy")).body.count, 180);
  });

  let letters, category;
  await step("learns a style from a category, and shows where each rule comes from", async () => {
    const sample = (await call(page, "GET", "/documents/?search=letter-land")).body.results[0];
    category = sample.category;
    for (const old of (await call(page, "GET", "/style-profiles/")).body) await call(page, "DELETE", `/style-profiles/${old.id}/`);
    await page.goto(`${BASE_URL}/styles`);
    await page.getByText("Learn a style from your documents").waitFor();
    await shot(page, "styles-start");
    await page.getByRole("button", { name: new RegExp(`^${sample.category_name} \\(`) }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Save" }).click();
    await page.getByText(/^Sign off with: “Yours faithfully/).waitFor({ timeout: 90000 });
    letters = Number(/styles\/(\d+)/.exec(page.url())[1]);
    await page.getByText("Number the paragraphs 1., 2., 3.").waitFor();
    await page.getByText(/\d of \d documents/).first().click();
    await page.getByRole("link", { name: /^letter-/ }).first().waitFor();
    await shot(page, "style-rules", { fullPage: true });
  });
  await step("lets a person correct the rules, and approves them", async () => {
    await page.getByRole("button", { name: "Add a rule" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("What is it about?").fill("Own");
    await page.keyboard.press("Enter");
    await dialog.getByLabel("The rule, as an instruction to a writer").fill("Never use capital letters for emphasis.");
    await shot(page, "style-add-rule");
    await dialog.getByRole("button", { name: "Save" }).click();
    await dialog.waitFor({ state: "hidden" });
    await page.getByText("Never use capital letters for emphasis.").waitFor();
    const toggle = page.getByRole("switch", { name: "Use the rule Page header" });
    if (await toggle.count()) {
      await toggle.click();
      await page.getByText("Off", { exact: true }).waitFor();
    }
    await page.getByRole("button", { name: "Approve", exact: true }).click();
    await page.getByRole("dialog").getByLabel("Note").fill("Checked by the office");
    await page.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
    await page.getByText("Version 1: in use").waitFor();
  });
  await step("analyzes again without losing what a person decided", async () => {
    await page.getByRole("tab", { name: /^Documents/ }).click();
    await page.getByRole("link", { name: "letter-land", exact: true }).waitFor();
    await shot(page, "style-documents");
    await page.getByRole("button", { name: "Analyze again" }).click();
    await until(page, "a second version", async () => (await call(page, "GET", `/style-profiles/${letters}/`)).body.draft === 2);
    await analyzed(page, letters);
    const rules = (await call(page, "GET", `/style-profiles/${letters}/versions/2/`)).body.rules;
    assert.ok(rules.some((rule) => rule.kind === "custom"));
    assert.ok(rules.every((rule) => rule.kind !== "page_header" || !rule.is_enabled));
    await page.getByRole("tab", { name: "Versions" }).click();
    await page.getByText("Checked by the office").waitFor();
    await shot(page, "style-versions");
    await page.getByRole("button", { name: "Open version 2" }).click();
    await page.getByRole("button", { name: "Discard" }).click();
    await page.getByRole("tooltip").getByRole("button", { name: "OK" }).click();
    await page.getByText("Version 1: in use").waitFor();
  });
  await step("compares two styles", async () => {
    const reports = (await call(page, "GET", "/documents/?search=report-")).body.results.filter((row) => row.title.startsWith("report-"));
    const made = (await call(page, "POST", "/style-profiles/", { name: "Technical reports", category: reports[0].category === category ? null : reports[0].category })).body;
    await call(page, "POST", `/style-profiles/${made.id}/documents/`, { documents: reports.map((row) => row.id) });
    assert.equal((await call(page, "POST", `/style-profiles/${made.id}/analyze/`)).status, 202);
    await analyzed(page, made.id);
    assert.equal((await call(page, "POST", `/style-profiles/${made.id}/versions/1/approve/`, {})).status, 200);
    await page.goto(`${BASE_URL}/styles/compare?a=${letters}:1&b=${made.id}:1`);
    await page.getByText(/Introduction; Methodology/).waitFor();
    await shot(page, "style-compare");
    await page.goto(`${BASE_URL}/styles`);
    await page.getByText("Technical reports").waitFor();
    await shot(page, "styles");
  });
  await step("collects terms, and a person decides", async () => {
    const found = await until(page, "suggestions", async () => {
      const rows = (await call(page, "GET", "/terms/suggestions/")).body;
      return rows.length && rows;
    });
    for (const old of (await call(page, "GET", "/terms/")).body) await call(page, "DELETE", `/terms/${old.id}/`);
    await page.goto(`${BASE_URL}/terms`);
    await page.getByRole("tab", { name: "Found in documents" }).click();
    await page.getByRole("button", { name: `Approve ${found[0].term}` }).waitFor();
    await shot(page, "term-suggestions");
    await page.getByRole("button", { name: "New term" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Term", { exact: true }).fill("valve");
    await dialog.getByLabel("Use it instead of").fill("faucet");
    await page.keyboard.press("Enter");
    await dialog.getByRole("button", { name: "Save" }).click();
    await dialog.waitFor({ state: "hidden" });
    await page.getByRole("tab", { name: "Approved terms" }).click();
    await page.getByText("faucet").waitFor();
    await shot(page, "terms");
  });

  await step("checks a text without a model", async () => {
    await page.goto(`${BASE_URL}/write?style=${letters}`);
    await page.getByText("Only check").click();
    await page.getByLabel("Your text").fill(INFORMAL.replace("old valve", "old faucet"));
    await page.getByRole("button", { name: "Check", exact: true }).click();
    await page.getByText(/% of the checked rules are followed/).waitFor();
    await page.getByText("“faucet”: use “valve”").waitFor();
    await shot(page, "write-check");
  });
  await step("turns a rough text into a letter, and compares the facts (model)", async () => {
    await page.getByText("Rewrite a text").click();
    await page.getByLabel("Your text").fill(INFORMAL);
    await page.getByRole("button", { name: "Rewrite", exact: true }).click();
    await page.getByLabel("Result").waitFor({ timeout: 180000 });
    await page.getByText(/% of the checked rules are followed/).waitFor();
    const text = await page.getByLabel("Result").inputValue();
    console.log(text.replace(/^/gm, "      | "));
    console.log(`      ${await page.getByText(/% of the checked rules are followed/).innerText()}. ${await page.getByText(/The original text/).innerText()}`);
    assert.match(text, /Yours faithfully/);
    await shot(page, "write-rewrite", { fullPage: true });
    await page.getByLabel("Result").fill(`${text}\n1 January 1999`);
    await page.getByRole("button", { name: "Check again" }).click();
    await page.getByText("Not in your text:").waitFor();
    await page.locator(".ant-tag", { hasText: "1 January 1999" }).waitFor();
  });
  await step("writes a new document, finds the style by itself, and can be stopped (model)", async () => {
    await page.goto(`${BASE_URL}/write`);
    await page.getByText("Write a new one").click();
    await page.getByLabel("What to write").fill("Write an official letter to the Regional Manager of the Eastern District. The repair of the boundary wall at Hilltop is approved. It must be finished by 31 October 2026 and may cost up to Rs. 80,000.");
    await page.getByRole("button", { name: "Write", exact: true }).click();
    await page.locator(".output", { hasText: /\w/ }).waitFor({ timeout: 120000 });
    await page.getByRole("button", { name: "Stop" }).click();
    await page.getByRole("button", { name: "Write", exact: true }).click();
    await page.getByLabel("Result").waitFor({ timeout: 180000 });
    await page.getByText(/asks for this/).waitFor();
    await shot(page, "write-draft", { fullPage: true });
  });

  await step("other people use approved styles, and only managers see the rest", async () => {
    const ids = [];
    for (const name of ["Engineering", "Finance"]) ids.push((await call(page, "POST", "/departments/", { code: `${name.toLowerCase()}-${run}`, name: `${name} ${run}` })).body.id);
    for (const [username, role, department] of [[`engadmin-${run}`, "department_admin", ids[0]], [`clerk-${run}`, "user", ids[1]]])
      assert.equal((await call(page, "POST", "/users/", { username, department, role, password: "Temporary-Phrase-1" })).status, 201);
    const manager = await newPage();
    await signIn(manager, `engadmin-${run}`, "Temporary-Phrase-1", "Own-Secret-Phrase-2");
    const own = (await call(manager, "POST", "/style-profiles/", { name: `Engineering notes ${run}`, department: ids[0] })).body;
    await call(manager, "POST", `/style-profiles/${own.id}/draft/`);
    assert.equal((await call(manager, "POST", `/style-profiles/${own.id}/rules/`, { kind: "person", value: "we" })).status, 201);
    assert.equal((await call(manager, "POST", `/style-profiles/${own.id}/versions/1/approve/`, {})).status, 200);
    const clerk = await newPage();
    await signIn(clerk, `clerk-${run}`, "Temporary-Phrase-1", "Own-Secret-Phrase-2");
    await clerk.goto(`${BASE_URL}/styles`);
    await clerk.getByText("Technical reports").waitFor();
    assert.equal(await clerk.getByText(`Engineering notes ${run}`).count(), 0);
    assert.equal(await clerk.getByRole("button", { name: "New writing style" }).count(), 0);
    await clerk.goto(`${BASE_URL}/styles/${letters}`);
    await clerk.getByText(/^Sign off with/).waitFor();
    assert.equal(await clerk.getByRole("switch").count(), 0);
    assert.equal((await call(clerk, "GET", `/style-profiles/${own.id}/`)).status, 404);
    assert.equal((await call(clerk, "POST", `/style-profiles/${letters}/draft/`)).status, 403);
    await call(page, "DELETE", `/style-profiles/${own.id}/`);
    assert.ok(problems.every((text) => /40[34]/.test(text)), problems.join("\n"));
    problems.length = 0;
  });
  await step("fits a phone, and works in the dark theme", async () => {
    await page.getByRole("button", { name: "Use the dark theme" }).click();
    await page.goto(`${BASE_URL}/styles/${letters}`);
    await page.getByText(/^Sign off with/).waitFor();
    await shot(page, "style-dark");
    await page.setViewportSize({ width: 390, height: 844 });
    for (const [name, address] of [["styles", "styles"], ["style", `styles/${letters}`], ["style-documents", `styles/${letters}?tab=documents`], ["style-compare", `styles/compare?a=${letters}:1`], ["terms", "terms"], ["write", "write"]]) {
      await page.goto(`${BASE_URL}/${address}`);
      await page.waitForTimeout(1000);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      assert.ok(overflow <= 0, `${name} is ${overflow}px too wide on a phone`);
      await shot(page, `phone-${name}`);
    }
  });
  assert.deepEqual(problems, []);
  console.log("All steps passed. Every request stayed on the server.");
} catch (error) {
  console.error(error, problems);
  let index = 0;
  for (const context of browser.contexts()) for (const page of context.pages()) await page.screenshot({ path: join(SHOTS ?? work, `failure-${index++}.png`) });
  process.exitCode = 1;
} finally {
  await browser.close();
}
