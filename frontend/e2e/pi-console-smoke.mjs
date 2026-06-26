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

    await waitForVisibleText(page, "API ready", 15_000);
    log("web_health", "ok");

    await waitForVisibleText(page, "Run Progress", 5_000);
    log("run_progress", "visible");

    const checkPc2Button = page.getByRole("button", { name: /Check PC2/i });
    await checkPc2Button.waitFor({ state: "visible", timeout: 5_000 });
    await checkPc2Button.click();
    await waitForVisibleText(page, "Worker Health", 10_000);
    await waitForVisibleText(page, "llama.cpp", 10_000);
    log("pc2_one_click_check", "ok");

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

    await page.getByRole("button", { name: /Run Guided Demo/i }).click();
    log("goal_created", "ok");
    log("guided_demo_run", "ok");

    await waitForVisibleText(page, "Subgroup metrics", timeoutMs);
    log("subgroup_metrics_step", "visible");

    await waitForVisibleText(page, "Final public report from", timeoutMs);
    log("final_report", "ok");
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
