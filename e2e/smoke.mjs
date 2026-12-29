// Drives a running installation in a real browser, from first sign-in to export and re-import.
// After the first run, the administrator's password is NEW_PASSWORD (Smoke-Test-Phrase-1).
//   BASE_URL=http://localhost:8080 ADMIN_PASSWORD=... GGUF=model.gguf HF_DIR=checkpoint-folder node e2e/smoke.mjs
// It creates users and models, so run it against a test installation, never a live one.
import { createRequire } from "node:module";
import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
const { chromium } = createRequire(import.meta.url)("playwright");

const { BASE_URL = "http://localhost:8080", ADMIN_PASSWORD, GGUF, HF_DIR, SHOTS } = process.env;
const run = Date.now().toString(36);
const { NEW_PASSWORD = "Smoke-Test-Phrase-1" } = process.env;
const work = mkdtempSync(join(tmpdir(), "smoke-"));
const browser = await chromium.launch();
const problems = [];

async function newPage(options = {}) {
  const context = await browser.newContext({ viewport: { width: 1360, height: 900 }, deviceScaleFactor: 2, ignoreHTTPSErrors: true, ...options });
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
const shot = (page, name) => SHOTS && page.screenshot({ path: join(SHOTS, `${name}.png`) });
async function step(name, action) {
  const started = Date.now();
  await action();
  console.log(`ok  ${name} (${((Date.now() - started) / 1000).toFixed(1)} s)`);
}
async function signIn(page, username, secret) {
  await page.goto(BASE_URL);
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(secret);
  await page.getByRole("button", { name: "Sign in" }).click();
}
async function replacePassword(page, from, to) {
  await page.getByLabel("Current password").fill(from);
  await page.getByLabel("New password", { exact: true }).fill(to);
  await page.getByLabel("Repeat the new password").fill(to);
  await page.getByRole("button", { name: "Change password" }).click();
  await page.getByText(/^Welcome/).waitFor();
}
const more = async (page, item) => {
  await page.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("menuitem", { name: item }).click();
};
const importRow = (page, name) => page.getByRole("row").filter({ hasText: `${name}:latest` });

try {
  const page = await newPage();
  await step("wrong password is refused", async () => {
    await signIn(page, "admin", "wrong");
    await page.getByText("Wrong username or password.").waitFor();
    problems.length = 0; // the browser logs the expected 401 and 400
  });
  await step("signs in, replacing a temporary password", async () => {
    await page.getByLabel("Password").fill(ADMIN_PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    const temporary = page.getByText("Choose your own password");
    await temporary.or(page.getByText(/^Welcome/)).waitFor();
    if (await temporary.isVisible()) await replacePassword(page, ADMIN_PASSWORD, NEW_PASSWORD);
  });
  const base = `base-${run}`;
  await step("imports a GGUF file through the browser", async () => {
    await page.goto(`${BASE_URL}/models/import`);
    await page.locator('input[type="file"]').first().setInputFiles(GGUF);
    await page.getByLabel("Name").fill(base);
    await page.getByRole("button", { name: "Import", exact: true }).click();
    await importRow(page, base).getByText("Done").first().waitFor({ timeout: 120000 });
    await shot(page, "import");
  });
  if (HF_DIR)
    await step("imports a training checkpoint and selects it as a base", async () => {
      const name = `hf-${run}`;
      await page.locator('input[type="file"]').nth(1).setInputFiles(HF_DIR);
      await page.getByLabel("Name").fill(name);
      await page.getByRole("button", { name: "Import", exact: true }).click();
      await importRow(page, name).getByText("Done").first().waitFor({ timeout: 120000 });
      await page.getByRole("link", { name: `${name}:latest` }).click();
      await page.getByRole("button", { name: "Use as training base" }).click();
      await page.getByRole("button", { name: "Remove as training base" }).waitFor();
      await shot(page, "checkpoint");
    });
  await step("tries, activates and sets the default model", async () => {
    await page.goto(`${BASE_URL}/models`);
    await page.getByRole("link", { name: `${base}:latest` }).click();
    await page.getByRole("heading", { name: `${base}:latest` }).waitFor();
    await page.getByText("What this model can do").waitFor();
    await shot(page, "model");
    await page.getByRole("tab", { name: "Try it" }).click();
    await page.getByLabel("Prompt").fill("Write one short sentence about letters.");
    await page.getByRole("button", { name: "Run prompt" }).click();
    await page.getByText(/tokens at .* tokens\/s/).waitFor({ timeout: 120000 });
    await page.getByRole("button", { name: "Activate for users" }).click();
    await page.getByRole("button", { name: "Make default" }).click();
    await page.getByText("Default", { exact: true }).first().waitFor();
  });
  await step("saves settings through the JSON editor, then restores version 1", async () => {
    await page.getByRole("tab", { name: "Settings", exact: true }).click();
    await page.getByLabel("Top K").fill("7");
    await page.getByText("JSON", { exact: true }).click();
    await page.locator(".monaco-editor").first().waitFor({ timeout: 30000 });
    await page.locator(".view-lines").getByText("top_k").waitFor();
    await page.locator(".view-lines").click();
    await page.keyboard.press("Control+A");
    await page.keyboard.press("Delete");
    await page.keyboard.insertText('{"top_k": 9, "seed": 3}');
    await shot(page, "json");
    await page.getByText("Basic", { exact: true }).click();
    assert.equal(await page.getByLabel("Top K").inputValue(), "9");
    await page.getByRole("button", { name: "Save as version 2" }).click();
    await page.getByRole("button", { name: "Save as version 3" }).waitFor();
    await page.getByRole("tab", { name: "Settings history" }).click();
    await page.getByRole("row", { name: /^.*v1/ }).getByRole("button", { name: "Restore" }).click();
    await page.getByRole("button", { name: "OK" }).click();
    await page.getByText("Restored from version 1").waitFor();
  });
  const custom = `letters-${run}`;
  await step("builds a custom model", async () => {
    await more(page, "Build a custom model");
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Name").fill(custom);
    await dialog.getByLabel("System prompt").fill("You write formal letters.");
    await dialog.getByLabel("Maximum output tokens").fill("30");
    await dialog.getByRole("button", { name: "Build model" }).click();
    await page.getByRole("heading", { name: `${custom}:latest` }).waitFor();
  });
  await step("exports a model and imports the package again", async () => {
    await page.getByRole("button", { name: "More actions" }).click();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("menuitem", { name: "Export with weights" }).click(),
    ]);
    const file = join(work, download.suggestedFilename());
    await download.saveAs(file);
    await page.goto(`${BASE_URL}/models/import`);
    await page.locator('input[type="file"]').first().setInputFiles(file);
    await page.getByLabel("Name").fill(`again-${run}`);
    await page.getByRole("button", { name: "Import", exact: true }).click();
    await importRow(page, `again-${run}`).getByText("Done").first().waitFor({ timeout: 120000 });
    await page.getByRole("link", { name: `again-${run}:latest` }).click();
    await page.getByRole("tab", { name: "Settings", exact: true }).click();
    assert.equal(await page.getByLabel("System prompt").inputValue(), "You write formal letters.");
  });
  await step("compares two models with one prompt", async () => {
    await page.goto(`${BASE_URL}/models`);
    for (const name of [base, custom]) await page.getByLabel(`Select ${name}:latest to compare`).check();
    await shot(page, "models");
    await page.getByRole("button", { name: "Compare selected" }).click();
    await page.getByLabel("Prompt").fill("Say hello.");
    await page.getByRole("button", { name: "Run prompt" }).click();
    await page.getByText(/tokens at .* tokens\/s/).nth(1).waitFor({ timeout: 120000 });
    await shot(page, "compare");
  });
  await step("deletes a model after its name is typed", async () => {
    await page.goto(`${BASE_URL}/models`);
    await page.getByRole("link", { name: `again-${run}:latest` }).click();
    await more(page, "Delete");
    await page.getByLabel("Model name").fill(`again-${run}:latest`);
    await page.getByRole("button", { name: "Delete model" }).click();
    await page.getByRole("heading", { name: "Models" }).waitFor();
    await page.getByRole("link", { name: `again-${run}:latest` }).waitFor({ state: "detached" });
  });
  const user = `user-${run}`;
  await step("adds a user", async () => {
    await page.goto(`${BASE_URL}/users`);
    await page.getByRole("button", { name: "Add user" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Username").fill(user);
    await dialog.getByLabel("Temporary password").fill("Temporary-Phrase-1");
    await dialog.getByRole("button", { name: "Add user" }).click();
    await page.getByRole("cell", { name: user }).waitFor();
    await shot(page, "users");
  });
  await step("the user sees only the active model and no administrator pages", async () => {
    const mine = await newPage();
    await signIn(mine, user, "Temporary-Phrase-1");
    await mine.getByText("Choose your own password").waitFor();
    problems.length = 0; // the expected 401 before sign-in
    await replacePassword(mine, "Temporary-Phrase-1", "Own-Secret-Phrase-2");
    assert.equal(await mine.getByRole("menuitem", { name: "Audit log" }).count(), 0);
    await shot(mine, "user-dashboard");
    await mine.goto(`${BASE_URL}/models`);
    await mine.getByRole("link", { name: `${base}:latest` }).click();
    assert.equal(await mine.getByRole("button", { name: "More actions" }).count(), 0);
    await mine.getByRole("tab", { name: "Try it" }).click();
    await mine.getByLabel("Prompt").fill("Say hello.");
    await mine.getByRole("button", { name: "Run prompt" }).click();
    await mine.getByText(/tokens at .* tokens\/s/).waitFor({ timeout: 120000 });
  });
  await step("shows health, audit log and dashboard", async () => {
    await page.goto(`${BASE_URL}/health`);
    await page.getByText("Every required service works.").waitFor();
    await shot(page, "health");
    await page.goto(`${BASE_URL}/audit`);
    await page.getByText(`created user ${user}`).waitFor();
    await shot(page, "audit");
    const socket = page.waitForEvent("websocket");
    await page.goto(BASE_URL);
const live = await socket;
    let dropped = false;
    live.on("close", () => (dropped = true));
    await live.waitForEvent("framereceived", { predicate: (frame) => frame.payload.includes("system_sample") });
    await page.waitForTimeout(8000); // longer than any idle timeout along the way
    assert.equal(dropped, false, "the live connection dropped");
    await page.getByRole("progressbar").first().waitFor();
    await page.waitForTimeout(500);
    if (SHOTS) await page.screenshot({ path: join(SHOTS, "dashboard.png"), fullPage: true });
    await page.getByRole("button", { name: /dark theme/ }).click();
    await page.waitForTimeout(500);
    if (SHOTS) await page.screenshot({ path: join(SHOTS, "dashboard-dark.png"), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(500);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 0, `the page is ${overflow}px too wide on a phone`);
    await shot(page, "phone");
  });
  assert.deepEqual(problems, []);
  console.log("All steps passed. Every request stayed on the server.");
} catch (error) {
  console.error(error, problems);
  for (const context of browser.contexts()) for (const page of context.pages()) await page.screenshot({ path: join(SHOTS ?? work, "failure.png") });
  process.exitCode = 1;
} finally {
  await browser.close();
}
