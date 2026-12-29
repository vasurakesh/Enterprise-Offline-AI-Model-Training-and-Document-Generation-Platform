// Drives documents and knowledge bases in a running installation, in a real browser.
//   cd backend && uv run python -m tests.samples ../samples && cd ..
//   BASE_URL=http://localhost:8080 ADMIN_PASSWORD=... SAMPLES=samples node e2e/documents.mjs
// It creates users and documents, so run it against a test installation, never a live one.
import { createRequire } from "node:module";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
const { chromium } = createRequire(import.meta.url)("playwright");

const { BASE_URL = "http://localhost:8080", ADMIN_PASSWORD, NEW_PASSWORD = "Smoke-Test-Phrase-1", SAMPLES = "samples", SHOTS } = process.env;
const run = Date.now().toString(36);
const work = mkdtempSync(join(tmpdir(), "documents-"));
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
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(first);
  await page.getByRole("button", { name: "Sign in" }).click();
  const temporary = page.getByText("Choose your own password");
  await temporary.or(page.getByText(/^Welcome/)).waitFor();
  if (await temporary.isVisible()) {
    await page.getByLabel("Current password").fill(first);
    await page.getByLabel("New password", { exact: true }).fill(later);
    await page.getByLabel("Repeat the new password").fill(later);
    await page.getByRole("button", { name: "Change password" }).click();
    await page.getByText(/^Welcome/).waitFor();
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
async function choose(page, label, option) {
  await page.getByLabel(label, { exact: true }).click();
  await page.locator(".ant-select-dropdown:visible").getByText(option, { exact: true }).click();
}
const row = (page, title) => page.getByRole("row").filter({ has: page.getByRole("link", { name: title, exact: true }) });
async function upload(page, files, count) {
  await page.locator('input[type="file"]').nth(1).setInputFiles(files);
  await page.getByRole("button", { name: `Upload ${count} ${count === 1 ? "file" : "files"}` }).click();
}

try {
  const page = await newPage();
  let hr, it;
  await step("signs in and prepares two departments", async () => {
    await signIn(page, "admin", ADMIN_PASSWORD, NEW_PASSWORD);
    hr = (await call(page, "POST", "/departments/", { code: `eng-${run}`, name: `Engineering ${run}` })).body.id;
    it = (await call(page, "POST", "/departments/", { code: `fin-${run}`, name: `Finance ${run}` })).body.id;
    for (const [username, department, role] of [[`eng-${run}`, hr, "department_admin"], [`fin-${run}`, it, "user"]])
      assert.equal((await call(page, "POST", "/users/", { username, department, role, password: "Temporary-Phrase-1" })).status, 201);
  });

  const files = readdirSync(SAMPLES).map((name) => resolve(SAMPLES, name));
  const letter = files.find((name) => name.endsWith("approval-letter.docx"));
  await step(`uploads ${files.length} files of different types with one refused`, async () => {
    const wrong = join(work, "wrong.pdf");
    writeFileSync(wrong, "this is not a PDF");
    await page.goto(`${BASE_URL}/documents/upload`);
    await choose(page, "Who can see it", "Whole organization");
    await upload(page, [...files, wrong], files.length + 1);
    await page.getByText(`${files.length} of ${files.length + 1} uploaded`).waitFor({ timeout: 60000 });
    await page.getByText("The content is not a PDF file, although its name says so.").first().waitFor();
    await shot(page, "upload");
    assert.equal(problems.filter((text) => text.includes("400")).length, 1);
    problems.length = 0;
  });
  await step("reads every document in the background", async () => {
    await page.getByRole("link", { name: "See progress in Documents" }).click();
    await page.getByRole("heading", { name: "Documents" }).waitFor();
    for (;;) {
      const { body } = await call(page, "GET", "/documents/?status=busy");
      if (!body.count) break;
      await page.waitForTimeout(1000);
    }
    const failed = (await call(page, "GET", "/documents/?status=failed")).body;
    assert.deepEqual(failed.results.map((item) => [item.title, item.latest.error]), []);
    // Without a reload: the page has to notice by itself.
    await row(page, "approval-letter").getByText("Ready").waitFor();
    await row(page, "approval-letter").getByText("Official letter").waitFor();
    await shot(page, "documents");
  });
  await step("shows a PDF with preview, sections and table", async () => {
    await page.getByRole("link", { name: "network-losses-report", exact: true }).click();
    const picture = page.getByAltText(/^Page 1 of/);
    await picture.waitFor();
    assert.ok(await picture.evaluate(async (image) => (await image.decode(), image.naturalWidth > 500)));
    await shot(page, "document-preview");
    await page.getByRole("button", { name: "Next page" }).click();
    await page.getByAltText(/^Page 2 of/).waitFor();
    await page.getByRole("tab", { name: "Extracted text" }).click();
    await page.getByRole("heading", { name: "3.1 Losses by zone" }).waitFor();
    await page.getByRole("columnheader", { name: "Before" }).waitFor();
    await page.getByLabel("Search in this document").fill("pressure");
    await page.keyboard.press("Enter");
    await page.getByText("Technical Report on Network Losses › 4 Conclusion").first().waitFor();
    await page.getByLabel("Search in this document").fill("");
    await page.keyboard.press("Enter");
    await page.getByRole("heading", { name: "3.1 Losses by zone" }).waitFor();
    await shot(page, "document-text");
  });
  await step("recognizes the text of a scan", async () => {
    await page.goto(`${BASE_URL}/documents`);
    await page.getByRole("link", { name: "stock-memorandum-scan", exact: true }).click();
    await page.getByText(/1 page, 9\d% average confidence/).waitFor();
    await page.getByRole("tab", { name: "Extracted text" }).click();
    await page.getByText("must submit").first().waitFor();
  });
  await step("edits details, adds a version and goes back", async () => {
    await page.goto(`${BASE_URL}/documents`);
    await page.getByRole("link", { name: "leave-policy", exact: true }).click();
    await page.getByRole("button", { name: "Edit details" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Title").fill(`Leave Policy ${run}`);
    await dialog.getByLabel("Document date").fill("2026-04-01");
    await dialog.getByRole("button", { name: "Save" }).click();
    await page.getByRole("heading", { name: `Leave Policy ${run}` }).waitFor();
    const next = join(work, "leave-policy.md");
    writeFileSync(next, readFileSync(join(SAMPLES, "leave-policy.md"), "utf8").replace("30", "35"));
    await page.getByRole("button", { name: "More actions" }).click();
    await page.getByRole("menuitem", { name: "Upload a new version" }).click();
    await page.locator("#version-file").setInputFiles(next);
    await page.getByLabel("What changed").fill("More annual leave");
    await page.getByRole("button", { name: "Upload version" }).click();
    await page.getByRole("cell", { name: "35", exact: true }).waitFor({ timeout: 30000 });
    await page.getByRole("tab", { name: "Versions (2)" }).click();
    await page.getByRole("button", { name: "Use this version" }).click();
    await page.getByRole("tab", { name: "Extracted text" }).click();
    await page.getByRole("cell", { name: "30", exact: true }).waitFor();
  });
  await step("downloads the original file unchanged", async () => {
    await page.goto(`${BASE_URL}/documents?search=approval-letter`);
    await page.getByRole("link", { name: "approval-letter", exact: true }).click();
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Download" }).click()]);
    const target = join(work, "copy.docx");
    await download.saveAs(target);
    assert.equal(download.suggestedFilename(), "approval-letter.docx");
    assert.ok(readFileSync(target).equals(readFileSync(letter)));
  });

  const engineer = await newPage();
  const base = `Pump records ${run}`;
  await step("a department administrator uploads a folder into a new knowledge base", async () => {
    await signIn(engineer, `eng-${run}`, "Temporary-Phrase-1", "Own-Secret-Phrase-2");
    await engineer.goto(`${BASE_URL}/knowledge-bases`);
    await engineer.getByRole("button", { name: "New knowledge base" }).click();
    await engineer.getByRole("dialog").getByLabel("Name").fill(base);
    await engineer.getByRole("dialog").getByRole("button", { name: "Save" }).click();
    await engineer.getByRole("heading", { name: base }).waitFor();
    await engineer.getByRole("button", { name: "Upload new" }).click();
    const folder = join(work, "pumps");
    mkdirSync(join(folder, "2026"), { recursive: true });
    writeFileSync(join(folder, "2026", "secret-plan.txt"), `PUMP PLAN ${run}\n\nOnly for engineering.`);
    writeFileSync(join(folder, "Thumbs.db"), "x");
    await engineer.locator('input[type="file"]').nth(2).setInputFiles(folder);
    await engineer.getByText("pumps/2026/secret-plan.txt").waitFor();
    await engineer.getByRole("button", { name: "Upload 1 file" }).click();
    await engineer.getByRole("link", { name: "Uploaded" }).click();
    await engineer.getByRole("link", { name: base }).click();
    await row(engineer, "secret-plan").getByText("Ready").waitFor();
    await engineer.getByRole("button", { name: "Add documents" }).click();
    await engineer.getByLabel("Select approval-letter").check();
    await engineer.getByRole("button", { name: "Add 1", exact: true }).click();
    await row(engineer, "approval-letter").waitFor();
    await engineer.getByText(/2 documents/).waitFor();
    await shot(engineer, "knowledge-base");
  });
  await step("another department sees the knowledge base without the restricted document", async () => {
    const finance = await newPage();
    await signIn(finance, `fin-${run}`, "Temporary-Phrase-1", "Own-Secret-Phrase-2");
    await finance.goto(`${BASE_URL}/knowledge-bases`);
    await finance.getByRole("link", { name: base }).click();
    await row(finance, "approval-letter").waitFor();
    await finance.getByText(/1 document(?!s)/).waitFor();
    assert.equal(await finance.getByText("secret-plan").count(), 0);
    assert.equal(await finance.getByRole("button", { name: "Add documents" }).count(), 0);
    const { id } = (await call(engineer, "GET", "/documents/?search=secret-plan")).body.results[0];
    for (const path of ["", "versions/1/file/", "versions/1/blocks/"])
      assert.equal((await call(finance, "GET", `/documents/${id}/${path}`)).status, 404);
    await finance.goto(`${BASE_URL}/documents/${id}`);
    await finance.getByText(/does not exist, or you don't have access/).waitFor();
    problems.length = 0; // the expected 404s
  });
  await step("changes several documents at once and deletes them", async () => {
    await page.goto(`${BASE_URL}/documents?type=data`);
    for (const name of ["assets", "stations"]) await page.getByLabel(`Select ${name}`).check();
    await page.getByRole("button", { name: "Add tags" }).click();
    await page.getByRole("dialog").getByLabel("Tags").fill(`run-${run}`);
    await page.keyboard.press("Enter");
    await page.getByRole("dialog").getByRole("button", { name: "Apply" }).click();
    await page.getByText("2 changed").waitFor();
    await page.goto(`${BASE_URL}/documents?tag=run-${run}`);
    for (const name of ["assets", "stations"]) await page.getByLabel(`Select ${name}`).check();
    await page.getByRole("button", { name: "Delete" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
    await page.getByText("No document matches these filters").waitFor();
  });
  await step("shows figures, categories and a phone layout", async () => {
    await page.goto(BASE_URL);
    await page.getByText("Documents you can open").waitFor();
    await page.waitForTimeout(800);
    await shot(page, "dashboard", { fullPage: true });
    await page.goto(`${BASE_URL}/documents/categories`);
    await page.getByText("yours faithfully").waitFor();
    await shot(page, "categories");
    await page.setViewportSize({ width: 390, height: 844 });
    for (const path of ["/documents", "/documents/upload", "/knowledge-bases", "/documents/categories"]) {
      await page.goto(BASE_URL + path);
      await page.waitForTimeout(800);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      assert.ok(overflow <= 0, `${path} is ${overflow}px too wide on a phone`);
    }
    await page.goto(`${BASE_URL}/documents?search=network`);
    await page.getByRole("link", { name: "network-losses-report", exact: true }).click();
    await page.getByAltText(/^Page 1 of/).waitFor();
    await page.waitForTimeout(500);
    assert.ok((await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)) <= 0);
    await shot(page, "phone");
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
