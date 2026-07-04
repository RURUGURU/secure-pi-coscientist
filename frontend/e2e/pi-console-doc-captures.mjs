import { chromium } from "playwright";
import { copyFile, mkdir, rm } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const uiUrl = process.env.PI_AGENT_UI_URL || "http://127.0.0.1:8765";
const token = process.env.PI_AGENT_WEB_TOKEN || "";
const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined;
const headless = process.env.PI_AGENT_UI_HEADLESS !== "0";
const timeoutMs = Number(process.env.PI_AGENT_UI_CAPTURE_TIMEOUT_MS || 90_000);
const allowLlmWaiting = process.env.PI_AGENT_UI_ALLOW_LLM_WAITING === "1";
const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(scriptDir, "..", "..");
const outputDir = path.resolve(repoRoot, process.env.PI_AGENT_DOC_SCREENSHOT_OUT_DIR || "docs/assets/screenshots");
const stagingDir = path.join(outputDir, `.capture-tmp-${process.pid}`);
const capturedFiles = [];

const viewport = { width: 1440, height: 920 };
const mobileViewport = { width: 390, height: 1200 };

function log(key, value) {
  console.log(`${key}=${value}`);
}

function outPath(filename) {
  return path.join(stagingDir, filename);
}

async function preparePage(browser, pageViewport) {
  const page = await browser.newPage({ viewport: pageViewport });
  page.setDefaultTimeout(timeoutMs);
  await page.goto(uiUrl, { waitUntil: "networkidle" });
  if (token) {
    await page.getByPlaceholder("API token").fill(token);
  }
  await page
    .locator(".header-status-card")
    .filter({ hasText: "API" })
    .filter({ hasText: "Ready" })
    .first()
    .waitFor({ state: "visible", timeout: 15_000 });
  return page;
}

async function captureViewport(page, filename) {
  const target = outPath(filename);
  await mkdir(path.dirname(target), { recursive: true });
  await page.screenshot({ path: target, fullPage: false });
  capturedFiles.push(filename);
  log("capture_staged", filename);
}

async function captureBoundedLocator(page, selector, filename, maxHeight) {
  const locator = page.locator(selector).first();
  await locator.waitFor({ state: "visible", timeout: 15_000 });
  await locator.scrollIntoViewIfNeeded();
  const box = await locator.boundingBox();
  if (!box) {
    throw new Error(`missing_capture_target:${selector}`);
  }
  const target = outPath(filename);
  await mkdir(path.dirname(target), { recursive: true });
  const currentViewport = page.viewportSize() || viewport;
  const x = Math.max(0, Math.floor(box.x));
  const y = Math.max(0, Math.floor(box.y));
  const width = Math.max(1, Math.min(Math.ceil(box.width), currentViewport.width - x));
  const height = Math.max(1, Math.min(Math.ceil(box.height), maxHeight, currentViewport.height - y));
  await page.screenshot({
    path: target,
    fullPage: false,
    clip: { x, y, width, height },
  });
  capturedFiles.push(filename);
  log("capture_staged", filename);
}

async function publishCaptures() {
  await mkdir(outputDir, { recursive: true });
  for (const filename of capturedFiles) {
    const source = path.join(stagingDir, filename);
    const target = path.join(outputDir, filename);
    await copyFile(source, target);
    log("capture_out", path.relative(repoRoot, target));
  }
}

async function waitForEitherVisibleText(page, leftText, rightText, timeout = timeoutMs) {
  const left = page
    .getByText(leftText, { exact: false })
    .first()
    .waitFor({ state: "visible", timeout })
    .then(() => leftText);
  const right = page
    .getByText(rightText, { exact: false })
    .first()
    .waitFor({ state: "visible", timeout })
    .then(() => rightText);
  return Promise.race([left, right]);
}

async function run() {
  log("doc_captures", "started");
  const browser = await chromium.launch({
    headless,
    ...(executablePath ? { executablePath } : {}),
  });

  try {
    const page = await preparePage(browser, viewport);
    await captureViewport(page, "secure-pi-console-overview-short.png");

    const mobilePage = await preparePage(browser, mobileViewport);
    await captureViewport(mobilePage, "secure-pi-console-mobile-short.png");
    await mobilePage.close();

    await page.getByRole("button", { name: /Developer/i }).click();
    await page.getByTestId("developer-mode-panel").waitFor({ state: "visible", timeout: 5_000 });

    await page.getByRole("button", { name: /Check Worker/i }).click();
    await page.getByText("Worker Health", { exact: false }).first().waitFor({ state: "visible", timeout: 15_000 });
    await page.getByText("llama.cpp", { exact: false }).first().waitFor({ state: "visible", timeout: 15_000 });
    await captureBoundedLocator(page, '[data-testid="operator-readiness-panel"]', "secure-pi-pc2-readiness-short.png", 788);

    await page.getByRole("button", { name: /Run Example Flow/i }).click();
    const terminalState = await waitForEitherVisibleText(page, "Final public report from", "PC2 local llama.cpp 준비", timeoutMs);
    if (terminalState.includes("llama.cpp")) {
      log("final_report", "waiting_for_llm");
      if (!allowLlmWaiting) {
        throw new Error("llm_waiting_without_final_report_capture");
      }
      await publishCaptures();
      log("doc_captures", "ok");
      return;
    }
    await captureBoundedLocator(page, '[data-testid="final-report-panel"]', "secure-pi-final-report-short.png", 920);
    await publishCaptures();
    log("final_report", "ok");
    log("doc_captures", "ok");
  } finally {
    await browser.close();
    await rm(stagingDir, { recursive: true, force: true }).catch(() => {});
  }
}

run().catch((error) => {
  console.error("doc_captures=failed");
  console.error(error?.stack || error?.message || String(error));
  process.exit(1);
});
