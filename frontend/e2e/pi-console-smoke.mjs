import { chromium } from "playwright";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const uiUrl = process.env.PI_AGENT_UI_URL || "http://127.0.0.1:8765";
const token = process.env.PI_AGENT_WEB_TOKEN || "";
const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined;
const headless = process.env.PI_AGENT_UI_HEADLESS !== "0";
const timeoutMs = Number(process.env.PI_AGENT_UI_SMOKE_TIMEOUT_MS || 60_000);
const screenshotPath = process.env.PI_AGENT_UI_SCREENSHOT_PATH || "";
const expectRegistryMismatch = process.env.PI_AGENT_UI_EXPECT_REGISTRY_MISMATCH === "1";
const allowLlmWaiting = process.env.PI_AGENT_UI_ALLOW_LLM_WAITING === "1";
const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(scriptDir, "..", "..");

function resolveRepoPath(value) {
  if (!value) {
    return "";
  }
  return path.isAbsolute(value) ? value : path.resolve(repoRoot, value);
}

function log(key, value) {
  console.log(`${key}=${value}`);
}

async function waitForVisibleText(page, text, timeout = 10_000) {
  await page.getByText(text, { exact: false }).first().waitFor({ state: "visible", timeout });
}

async function waitForEitherVisibleText(page, leftText, rightText, timeout = 10_000) {
  const left = page.getByText(leftText, { exact: false }).first().waitFor({ state: "visible", timeout }).then(() => leftText);
  const right = page.getByText(rightText, { exact: false }).first().waitFor({ state: "visible", timeout }).then(() => rightText);
  return Promise.race([left, right]);
}

async function run() {
  log("ui_smoke", "started");
  log("ui_url", uiUrl);

  const browser = await chromium.launch({
    headless,
    ...(executablePath ? { executablePath } : {}),
  });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1200 } });
  page.setDefaultTimeout(timeoutMs);

  try {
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
    log("web_health", "ok");

    await waitForVisibleText(page, "Run Progress", 5_000);
    log("run_progress", "visible");

    const developerPanelVisible = await page.getByTestId("developer-mode-panel").isVisible().catch(() => false);
    if (developerPanelVisible) {
      throw new Error("developer_mode_visible_by_default");
    }
    const runExampleVisible = await page.getByRole("button", { name: /Run Example Flow/i }).isVisible().catch(() => false);
    if (runExampleVisible) {
      throw new Error("test_controls_visible_by_default");
    }
    log("developer_controls_default_hidden", "ok");

    await page.getByRole("button", { name: /Developer/i }).click();
    await page.getByTestId("developer-mode-panel").waitFor({ state: "visible", timeout: 5_000 });
    await waitForVisibleText(page, "Developer Tests", 5_000);
    log("developer_mode", "visible");

    const checkPc2Button = page.getByRole("button", { name: /Check Worker/i });
    await checkPc2Button.waitFor({ state: "visible", timeout: 5_000 });
    await checkPc2Button.click();
    await waitForVisibleText(page, "Worker Health", 10_000);
    await waitForVisibleText(page, "llama.cpp", 10_000);
    await waitForVisibleText(page, "readiness", 10_000);
    log("worker_readiness_check", "ok");

    const registryMismatch = await page.getByText("registry mismatch", { exact: false }).first().isVisible().catch(() => false);
    if (registryMismatch) {
      log("worker_registry_mismatch", "detected");
      if (!expectRegistryMismatch) {
        throw new Error("worker_registry_mismatch");
      }
      if (screenshotPath) {
        const resolvedScreenshotPath = resolveRepoPath(screenshotPath);
        await mkdir(path.dirname(resolvedScreenshotPath), { recursive: true });
        await page.screenshot({ path: resolvedScreenshotPath, fullPage: true });
        log("screenshot_out", resolvedScreenshotPath);
      }
      log("ui_smoke", "ok");
      return;
    }

    await page.getByRole("button", { name: /Run Example Flow/i }).click();
    log("goal_created", "ok");
    log("guided_demo_run", "ok");
    await waitForVisibleText(page, "좋습니다. 이 연구 질문을 goal로", timeoutMs);
    await waitForVisibleText(page, "public event #", timeoutMs);
    log("chat_transcript", "conversational");

    await waitForVisibleText(page, "Split leakage detail", timeoutMs);
    log("split_leakage_step", "visible");

    await waitForVisibleText(page, "Subgroup metrics", timeoutMs);
    log("subgroup_metrics_step", "visible");

    const terminalState = await waitForEitherVisibleText(page, "Final public report from", "PC2 local llama.cpp 준비", timeoutMs);
    if (terminalState.includes("llama.cpp")) {
      log("llm_waiting", "visible");
      if (!allowLlmWaiting) {
        throw new Error("llm_waiting_without_final_report");
      }
      if (screenshotPath) {
        const resolvedScreenshotPath = resolveRepoPath(screenshotPath);
        await mkdir(path.dirname(resolvedScreenshotPath), { recursive: true });
        await page.screenshot({ path: resolvedScreenshotPath, fullPage: true });
        log("screenshot_out", resolvedScreenshotPath);
      }
      log("ui_smoke", "ok");
      return;
    }

    await waitForVisibleText(page, "Final public report from", timeoutMs);
    log("final_report", "ok");
    await waitForVisibleText(page, "Final report가 준비됐습니다", 10_000);
    await waitForVisibleText(page, "Download Evidence Summary", 5_000);
    log("evidence_summary_export", "visible");
    await waitForVisibleText(page, "Markdown", 5_000);
    await waitForVisibleText(page, "HTML", 5_000);
    await waitForVisibleText(page, "Print / PDF", 5_000);
    log("report_exports", "visible");

    if (screenshotPath) {
      const resolvedScreenshotPath = resolveRepoPath(screenshotPath);
      await mkdir(path.dirname(resolvedScreenshotPath), { recursive: true });
      await page.screenshot({ path: resolvedScreenshotPath, fullPage: true });
      log("screenshot_out", resolvedScreenshotPath);
    }

    log("ui_smoke", "ok");
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  console.error(`ui_smoke=failed`);
  console.error(error?.stack || error?.message || String(error));
  process.exit(1);
});
