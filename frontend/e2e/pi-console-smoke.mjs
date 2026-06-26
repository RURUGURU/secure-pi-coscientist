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

async function clickIfVisible(page, name, timeout = 1_500) {
  const button = page.getByRole("button", { name });
  try {
    await button.first().waitFor({ state: "visible", timeout });
    await button.first().click();
    return true;
  } catch {
    return false;
  }
}

async function waitForVisibleText(page, text, timeout = 10_000) {
  await page.getByText(text, { exact: false }).first().waitFor({ state: "visible", timeout });
}

async function hasVisibleText(page, text) {
  return page.getByText(text, { exact: false }).first().isVisible().catch(() => false);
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

    await page.getByRole("button", { name: /Start Goal Session/i }).click();
    await waitForVisibleText(page, "human approval required", 15_000);
    log("goal_created", "ok");
    log("proposal_created", "ok");

    const actions = [
      { name: /Approve proposal/i, key: "proposal_approved" },
      { name: /Run approved step/i, key: "approved_step_run" },
      { name: /Acknowledge Review/i, key: "data_review_acknowledged" },
      { name: /Finalize Report/i, key: "final_report_requested" },
      { name: /Auto Continue/i, key: "auto_continue" },
    ];

    const seen = new Set();
    for (let index = 0; index < 24; index += 1) {
      if (await hasVisibleText(page, "Final public report from")) {
        break;
      }
      let clicked = false;
      for (const action of actions) {
        if (await clickIfVisible(page, action.name)) {
          seen.add(action.key);
          log(action.key, "ok");
          clicked = true;
          await page.waitForTimeout(700);
          break;
        }
      }
      if (!clicked) {
        await page.waitForTimeout(800);
      }
    }

    await waitForVisibleText(page, "Final public report from", 20_000);
    log("final_report", "ok");

    if (screenshotPath) {
      const resolvedScreenshotPath = resolveRepoPath(screenshotPath);
      await mkdir(path.dirname(resolvedScreenshotPath), { recursive: true });
      await page.screenshot({ path: resolvedScreenshotPath, fullPage: true });
      log("screenshot_out", resolvedScreenshotPath);
    }

    if (!seen.has("proposal_approved")) {
      throw new Error("proposal_approved_not_observed");
    }
    if (!seen.has("approved_step_run")) {
      throw new Error("approved_step_run_not_observed");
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
