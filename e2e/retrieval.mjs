// Drives search, AI chat and connections in a running installation, in a real browser.
//   cd backend && uv run python -m tests.samples ../samples && cd ..
//   BASE_URL=http://localhost:8080 ADMIN_PASSWORD=... SAMPLES=samples node e2e/retrieval.mjs
// It needs at least one model in Ollama; MODEL names the one to use. Small models answer worse, so only
// the steps marked with "model" depend on the wording of an answer, and they accept a refusal.
// It creates users and documents, so run it against a test installation, never a live one.
import { createRequire } from "node:module";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
const { chromium } = createRequire(import.meta.url)("playwright");

const { BASE_URL = "http://localhost:8080", ADMIN_PASSWORD, NEW_PASSWORD = "Smoke-Test-Phrase-1", SAMPLES = "samples", MODEL, SHOTS } = process.env;
const run = Date.now().toString(36);
const work = mkdtempSync(join(tmpdir(), "retrieval-"));
const browser = await chromium.launch();
const problems = [];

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
async function upload(page, files, visibility) {
  await page.goto(`${BASE_URL}/documents/upload`);
  await page.getByLabel("Who can see it", { exact: true }).click();
  await page.locator(".ant-select-dropdown:visible").getByText(visibility, { exact: true }).click();
  await page.locator('input[type="file"]').nth(1).setInputFiles(files);
  await page.getByRole("button", { name: `Upload ${files.length} ${files.length === 1 ? "file" : "files"}` }).click();
  await page.getByRole("link", { name: "Uploaded", exact: true }).nth(files.length - 1).waitFor();
}
async function searchable(page) {
  for (let wait = 0; wait < 120; wait++) {
    const busy = (await call(page, "GET", "/documents/?status=busy")).body.count;
    const index = (await call(page, "GET", "/search-index/")).body;
    if (!busy && !index.waiting) return assert.deepEqual([index.failed, index.problems], [0, []]);
    await page.waitForTimeout(1000);
  }
  throw new Error("The documents did not become searchable within two minutes");
}
async function search(page, text) {
  await page.goto(`${BASE_URL}/search`);
  await page.getByLabel("Search all documents").fill(text);
  await page.keyboard.press("Enter");
  await page.getByText(/passages? found, in|^No passage matches|^Nothing found/).first().waitFor();
}
/** Asks in the open conversation, and returns the finished answer as the server stored it. */
async function ask(page, question) {
  await page.getByLabel("Your question").fill(question);
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await page.getByRole("button", { name: "Stop" }).waitFor();
  await page.getByRole("button", { name: "Ask", exact: true }).waitFor({ timeout: 180000 });
  const id = /\/chat\/(\d+)/.exec(page.url())[1];
  const { messages } = (await call(page, "GET", `/conversations/${id}/`)).body;
  return messages.at(-1);
}

try {
  const page = await newPage();
  await step("signs in, and every service is healthy", async () => {
    await signIn(page, "admin", ADMIN_PASSWORD, NEW_PASSWORD);
    let report;
    for (let wait = 0; wait < 60; wait++) {
      report = (await call(page, "GET", "/health/")).body;
      if (report.healthy) break;
      await page.waitForTimeout(1000);
    }
    assert.ok(report.healthy, JSON.stringify(report.checks));
    problems.length = 0;
  });
  await step("has a default model", async () => {
    await call(page, "POST", "/models/sync/");
    const models = (await call(page, "GET", "/models/")).body.filter((model) => model.kind === "runtime" && model.is_present);
    const model = models.find((item) => item.name === MODEL) ?? models.find((item) => item.is_default) ?? models[0];
    assert.ok(model, "Ollama has no model");
    await call(page, "POST", `/models/${model.id}/active/`, { value: true });
    assert.equal((await call(page, "POST", `/models/${model.id}/default/`)).status, 200);
  });
  await step("makes new documents searchable without being told", async () => {
    const names = ["travel-policy-2023.txt", "travel-policy-2026.txt", "flow-metering-sor.docx", "network-losses-report.pdf", "leave-policy.md", "lakeside-progress-note.txt"];
    const missing = [];
    for (const name of names) {
      const title = name.replace(/\.\w+$/, "");
      const word = title === "leave-policy" ? "leave policy" : title;
      const found = [(await call(page, "GET", `/documents/?search=${title}`)).body, (await call(page, "GET", `/documents/?search=${encodeURIComponent(word)}`)).body];
      if (!found.some((item) => item.count)) missing.push(resolve(SAMPLES, name));
    }
    if (missing.length) await upload(page, missing, "Whole organization");
    await searchable(page);
  });

  await step("finds a passage by meaning and opens it in the document", async () => {
    await search(page, "How long are meters tried out before acceptance?");
    await shot(page, "search");
    const first = page.getByRole("link", { name: "flow-metering-sor", exact: true }).first();
    await first.click();
    await page.getByRole("tab", { name: "Extracted text" }).waitFor();
    const place = page.locator(".found");
    await place.waitFor();
    assert.match(await place.innerText(), /72 hours/);
    assert.ok(await place.evaluate((element) => element.getBoundingClientRect().top < innerHeight), "scrolls to the passage");
    await shot(page, "search-in-document");
  });
  await step("finds a document by its number, and says what replaced it", async () => {
    await search(page, "HR/POL/2023/4");
    await page.getByText("Superseded by").first().waitFor();
    await page.getByRole("link", { name: "travel-policy-2023", exact: true }).first().click();
    await page.getByRole("tab", { name: "Connections" }).click();
    await page.getByText("Superseded by", { exact: true }).waitFor();
    await page.getByRole("link", { name: "travel-policy-2026" }).first().waitFor();
    await shot(page, "document-connections");
  });
  await step("shows names and terms with the places that mention them", async () => {
    await page.goto(`${BASE_URL}/connections`);
    await page.getByRole("link", { name: "Statement of Requirements" }).first().waitFor();
    await shot(page, "connections");
    await page.getByLabel("Search names and terms").fill("lakeside");
    await page.keyboard.press("Enter");
    await page.getByRole("link", { name: "Lakeside Pumping Station" }).first().click();
    await page.getByText("Mentioned together with").waitFor();
    await page.getByRole("link", { name: /^Show/ }).first().waitFor();
    await shot(page, "entity");
  });

  let conversation;
  await step("answers a question from the documents (model)", async () => {
    await page.goto(`${BASE_URL}/chat`);
    await page.getByText("Ask your documents").waitFor();
    const answer = await ask(page, "How long is a meter tested before we accept it?");
    conversation = page.url();
    console.log(`      ${answer.check_result.status}: ${answer.content}`);
    assert.equal(answer.status, "done", answer.error);
    assert.ok(answer.sources.some((source) => source.title === "flow-metering-sor"));
    const numbers = answer.sources.map((source) => source.number);
    assert.ok((answer.check_result.cited ?? []).every((number) => numbers.includes(number)));
    await page.getByRole("button", { name: /Show source|^\[1\]/ }).first().click();
    await page.getByRole("dialog").getByRole("link", { name: "Open in the document" }).waitFor();
    await page.waitForTimeout(400);
    await shot(page, "chat-source");
    await page.keyboard.press("Escape");
    await page.getByRole("dialog").waitFor({ state: "hidden" });
  });
  await step("understands a follow-up question, and keeps the conversation (model)", async () => {
    const answer = await ask(page, "And what is the allowance for official travel?");
    console.log(`      ${answer.check_result.status}: ${answer.content}`);
    assert.equal(answer.status, "done", answer.error);
    assert.ok(answer.sources.some((source) => source.title === "travel-policy-2026"));
    await page.waitForTimeout(400);
    await shot(page, "chat");
    await page.reload();
    await page.getByRole("link", { name: "How long is a meter tested before we accept it?" }).first().waitFor();
    assert.equal(await page.locator(".question").count(), 2);
  });
  await step("says so when the documents don't know", async () => {
    await page.getByRole("button", { name: "New conversation" }).click();
    await page.getByText("Ask your documents").waitFor();
    const answer = await ask(page, "What is the boiling point of mercury?");
    assert.deepEqual([answer.check_result.status, answer.sources], ["refused", []]);
    await page.getByText(/do not contain enough information/).waitFor();
  });
  await step("stops a long answer", async () => {
    await page.getByRole("button", { name: "New conversation" }).click();
    await page.getByText("Model only").click();
    await page.getByLabel("Your question").fill("Write a very long story about a river, with at least forty chapters.");
    await page.getByRole("button", { name: "Ask", exact: true }).click();
    await page.locator(".answer").waitFor({ timeout: 120000 });
    await page.getByRole("button", { name: "Stop" }).click();
    await page.getByText("Stopped before the end.").waitFor();
    const id = /\/chat\/(\d+)/.exec(page.url())[1];
    const [before, after] = [0, 1500].map(async (pause) => {
      await page.waitForTimeout(pause);
      return (await call(page, "GET", `/conversations/${id}/`)).body.messages.at(-1);
    });
    assert.equal((await before).status, "stopped");
    assert.equal((await after).content, (await before).content);
  });

  await step("another department neither finds nor is told restricted content", async () => {
    const ids = [];
    for (const name of ["Engineering", "Finance"]) ids.push((await call(page, "POST", "/departments/", { code: `${name.toLowerCase()}-${run}`, name: `${name} ${run}` })).body.id);
    for (const [index, username] of [`engineer-${run}`, `finance-${run}`].entries())
      assert.equal((await call(page, "POST", "/users/", { username, department: ids[index], role: "user", password: "Temporary-Phrase-1" })).status, 201);
    const engineer = await newPage();
    await signIn(engineer, `engineer-${run}`, "Temporary-Phrase-1", "Own-Secret-Phrase-2");
    const file = join(work, `restricted-${run}.txt`);
    writeFileSync(file, `RESERVE PLAN ${run}\n\nThe emergency reserve of project Zephyr is kept in the northern warehouse.\n`);
    await upload(engineer, [file], "Department");
    await searchable(page);
    const question = "Where is the emergency reserve of project Zephyr kept?";
    await search(engineer, question);
    await engineer.getByRole("link", { name: `restricted-${run}` }).first().waitFor();
    const finance = await newPage();
    await signIn(finance, `finance-${run}`, "Temporary-Phrase-1", "Own-Secret-Phrase-2");
    await search(finance, question);
    assert.equal(await finance.getByText(/Zephyr is kept|restricted-/).count(), 0);
    await finance.goto(`${BASE_URL}/chat`);
    const refused = await ask(finance, question);
    assert.ok(!JSON.stringify(refused).includes("warehouse"), JSON.stringify(refused));
    // Sharing works at once, and so does taking it back, even for answers given in between.
    const { id } = (await call(page, "GET", `/documents/?search=restricted-${run}`)).body.results[0];
    assert.equal((await call(page, "PATCH", `/documents/${id}/`, { shared_departments: [ids[1]] })).status, 200);
    const told = await ask(finance, question);
    assert.ok(told.sources.some((source) => source.document === id));
    assert.equal((await call(page, "PATCH", `/documents/${id}/`, { shared_departments: [] })).status, 200);
    await finance.reload();
    await finance.getByRole("button", { name: /No longer shared with you/ }).first().waitFor();
    // Conversations are private, even towards an administrator.
    assert.equal((await call(page, "GET", `/conversations/${/\/chat\/(\d+)/.exec(finance.url())[1]}/`)).status, 404);
    await call(page, "DELETE", `/documents/${id}/`);
    await search(engineer, question);
    assert.equal(await engineer.getByText(/Zephyr is kept/).count(), 0);
    assert.ok(problems.every((text) => text.includes("404")), problems.join("\n"));
    problems.length = 0;
  });
  await step("shows the index to administrators, and rebuilds it", async () => {
    await page.goto(`${BASE_URL}/health`);
    await page.getByText("Every required service works.").waitFor();
    await page.getByText(/^Embedding model/).waitFor();
    await shot(page, "health", { fullPage: true });
    await page.getByRole("button", { name: "Build again" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Build again" }).click();
    await page.getByText("The index is being built again").waitFor();
    await page.waitForTimeout(2000);
    await searchable(page);
    await search(page, "meter acceptance");
    await page.getByRole("link", { name: "flow-metering-sor", exact: true }).first().waitFor();
    await page.goto(BASE_URL);
    await page.getByText("Vector database").waitFor();
    await page.waitForTimeout(800);
    await shot(page, "dashboard", { fullPage: true });
  });
  await step("fits a phone", async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    for (const [name, address] of [["chat", conversation], ["search", `${BASE_URL}/search?q=travel%20allowance`], ["connections", `${BASE_URL}/connections`], ["health", `${BASE_URL}/health`]]) {
      await page.goto(address);
      await page.waitForTimeout(1200);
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
