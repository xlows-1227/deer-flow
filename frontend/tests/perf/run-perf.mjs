/**
 * Reproducible streaming-performance harness for the chat page.
 *
 * It serves a fake LangGraph backend that pushes a ~5k-char assistant reply
 * token by token (20ms cadence), opens the real chat page in Chromium and
 * records:
 *   - React commit count (via a stub React DevTools hook, works on prod builds)
 *   - long tasks (PerformanceObserver "longtask")
 *   - long animation frames (PerformanceObserver "long-animation-frame"):
 *     total scripting time, longest frame, blocking duration
 *   - the finalize window (the frame(s) that parse markdown after streaming ends)
 *
 * Usage (from frontend/):
 *   pnpm build            # or: pnpm dev server already running on PERF_BASE_URL
 *   node tests/perf/run-perf.mjs [--label=baseline]
 *
 * Env knobs: PERF_PORT, PERF_NEXT_PORT, PERF_BASE_URL, PERF_CHUNK_DELAY,
 *            PERF_CHUNK_SIZE, PERF_TOTAL_CHARS, PERF_HISTORY_TURNS,
 *            PERF_RUNS, PERF_REGRESSION=1, PERF_HEADFUL=1,
 *            PERF_DEBUG=1 (dump body/console per run),
 *            PERF_WHOLE=1 / PERF_MINIMAL=1 (transport diagnostics: serve the
 *            whole SSE body at once, or a minimal values+end stream)
 */
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "@playwright/test";

import {
  REPLY,
  THREAD_ID,
  buildSseBody,
  resetPerfState,
  startPerfServer,
} from "./perf-server.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_ROOT = path.resolve(__dirname, "../..");
const MOCK_PORT = Number(process.env.PERF_PORT ?? 3399);
const NEXT_PORT = Number(process.env.PERF_NEXT_PORT ?? 3398);
// The mock server is the public origin: it serves the fake LangGraph API and
// reverse-proxies everything else to the Next.js server (same-origin SSE).
const BASE_URL = process.env.PERF_BASE_URL ?? `http://127.0.0.1:${MOCK_PORT}`;
const LABEL =
  process.argv.find((arg) => arg.startsWith("--label="))?.split("=")[1] ??
  "run";
const FINAL_MARKER = "PERF_STREAM_END";

const INSTRUMENTATION = () => {
  const perf = {
    commits: [],
    longtasks: [],
    loaf: [],
    lastMutationAt: 0,
    mutations: 0,
    startedAt: 0,
  };
  window.__PERF__ = perf;

  const hook = {
    supportsFiber: true,
    isDisabled: false,
    renderers: new Map(),
    _nextId: 1,
    inject(renderer) {
      const id = this._nextId += 1;
      this.renderers.set(id, renderer);
      return id;
    },
    onCommitFiberRoot() {
      perf.commits.push(performance.now());
    },
    onCommitFiberUnmount() {},
    onPostCommitFiberRoot() {},
    onScheduleFiberRoot() {},
    checkDCE() {},
    getFiberRoots() {
      return new Set();
    },
    sub() {},
    on() {},
    off() {},
    emit() {},
  };
  Object.defineProperty(window, "__REACT_DEVTOOLS_GLOBAL_HOOK__", {
    value: hook,
    configurable: true,
  });

  try {
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        perf.longtasks.push({ start: entry.startTime, duration: entry.duration });
      }
    }).observe({ entryTypes: ["longtask"] });
  } catch {
    /* unsupported */
  }

  try {
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        const scripts = entry.scripts ?? [];
        let scriptDuration = 0;
        for (const script of scripts) scriptDuration += script.duration ?? 0;
        perf.loaf.push({
          start: entry.startTime,
          duration: entry.duration,
          script: scriptDuration,
          blocking: entry.blockingDuration ?? 0,
        });
      }
    }).observe({ entryTypes: ["long-animation-frame"] });
  } catch {
    /* unsupported */
  }

  try {
    const observer = new MutationObserver(() => {
      perf.mutations += 1;
      perf.lastMutationAt = performance.now();
    });
    const attach = () => {
      if (document.documentElement) {
        observer.observe(document.documentElement, {
          subtree: true,
          childList: true,
          characterData: true,
        });
      }
    };
    // addInitScript runs before the document exists.
    if (document.documentElement) attach();
    else document.addEventListener("DOMContentLoaded", attach, { once: true });
  } catch {
    /* unsupported */
  }

  window.__PERF_RESET__ = () => {
    perf.commits.length = 0;
    perf.longtasks.length = 0;
    perf.loaf.length = 0;
    perf.lastMutationAt = 0;
    perf.mutations = 0;
    perf.stream = null;
    perf.samples = [];
    perf.markerAt = 0;
    perf.startedAt = performance.now();
    if (window.__PERF_SAMPLER__) clearInterval(window.__PERF_SAMPLER__);
    window.__PERF_SAMPLER__ = setInterval(() => {
      perf.samples.push([
        Math.round(performance.now() - perf.startedAt),
        document.body.textContent?.length ?? 0,
        perf.commits.length,
      ]);
      if (!perf.markerAt && window.__PERF_MARKER__) {
        // textContent 不触发布局，30KB 扫描成本可忽略；用它精确定位“收尾那一帧”。
        if (document.body.textContent?.includes(window.__PERF_MARKER__)) {
          perf.markerAt = performance.now();
        }
      }
    }, 100);
  };
  window.__PERF_STOP_SAMPLER__ = () => {
    if (window.__PERF_SAMPLER__) clearInterval(window.__PERF_SAMPLER__);
    window.__PERF_SAMPLER__ = null;
  };

  // Observe the SSE response so a "nothing rendered" failure can be attributed
  // to transport (no chunks) vs. rendering (chunks but no commit).
  if (!window.__PERF_NO_FETCH_PATCH__) {
    const originalFetch = window.fetch;
  window.fetch = async (...args) => {
    const res = await originalFetch(...args);
    const url = typeof args[0] === "string" ? args[0] : args[0]?.url ?? "";
    if (url.includes("/runs/stream") && res.body) {
      const info = {
        url,
        status: res.status,
        contentType: res.headers.get("content-type"),
        chunks: 0,
        bytes: 0,
        firstChunkAt: 0,
        lastChunkAt: 0,
      };
      perf.stream = info;
      const [forApp, forProbe] = res.body.tee();
      (async () => {
        const reader = forProbe.getReader();
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          info.chunks += 1;
          info.bytes += value?.length ?? 0;
          info.firstChunkAt ||= performance.now();
          info.lastChunkAt = performance.now();
        }
      })().catch(() => {});
      return new Response(forApp, {
        status: res.status,
        statusText: res.statusText,
        headers: res.headers,
      });
    }
    return res;
    };
  }
  window.__PERF_DUMP__ = () => ({ ...perf });
};

function startNextServer() {
  const nextBin = path.join(FRONTEND_ROOT, "node_modules", "next", "dist", "bin", "next");
  const mode = process.env.PERF_DEV === "1" ? "dev" : "start";
  const child = spawn(
    process.execPath,
    [nextBin, mode, "-p", String(NEXT_PORT)],
    {
    cwd: FRONTEND_ROOT,
    env: {
      ...process.env,
      NODE_ENV: mode === "dev" ? "development" : "production",
      SKIP_ENV_VALIDATION: "1",
      DEER_FLOW_AUTH_DISABLED: "1",
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  child.stdout.on("data", (d) => process.stdout.write(`[next] ${d}`));
  child.stderr.on("data", (d) => process.stderr.write(`[next] ${d}`));
  return child;
}

async function waitForServer(url, timeoutMs = 90_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url, { redirect: "manual" });
      if (res.status < 500) return;
    } catch {
      /* not ready */
    }
    await sleep(500);
  }
  throw new Error(`server did not become ready: ${url}`);
}

function percentile(values, p) {
  if (values.length === 0) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const index = Math.min(sorted.length - 1, Math.floor((p / 100) * sorted.length));
  return sorted[index];
}

function summarize(raw, tEnd) {
  const commits = raw.commits;
  const gaps = [];
  for (let i = 1; i < commits.length; i += 1) {
    gaps.push({ gap: commits[i] - commits[i - 1], at: commits[i] });
  }
  const longtasks = raw.longtasks;
  const loaf = raw.loaf;
  // “收尾那一帧” = 包含 marker 出现时刻的那个 LoAF 帧（流结束时的一次性
  // markdown parse / 代码高亮 / mermaid 都发生在这一帧里）。
  const finalizeFrame = loaf.find(
    (entry) => entry.start <= tEnd && entry.start + entry.duration >= tEnd,
  );
  const postFinalize = loaf.filter(
    (entry) => entry.start > tEnd && entry.start < tEnd + 2000,
  );
  const streamLoaf = loaf.filter((entry) => entry.start + entry.duration < tEnd);
  const sum = (list, key) =>
    list.reduce((total, entry) => total + (entry[key] ?? 0), 0);
  const max = (list, key) =>
    list.reduce((current, entry) => Math.max(current, entry[key] ?? 0), 0);
  const streamEnd = commits.length > 0 ? commits[commits.length - 1] : 0;
  const topGaps = [...gaps]
    .sort((a, b) => b.gap - a.gap)
    .slice(0, 5)
    .map((entry) => ({
      gapMs: Math.round(entry.gap),
      atMs: Math.round(entry.at - raw.startedAt),
    }));
  const topFrames = [...loaf]
    .sort((a, b) => b.duration - a.duration)
    .slice(0, 5)
    .map((entry) => ({
      durationMs: Math.round(entry.duration),
      scriptMs: Math.round(entry.script),
      atMs: Math.round(entry.start - raw.startedAt),
    }));

  return {
    label: LABEL,
    totalMs: Math.round(streamEnd - raw.startedAt),
    timeToMarkerMs: Math.round(tEnd - raw.startedAt),
    replyChars: REPLY.length,
    domMutations: raw.mutations,
    commits: commits.length,
    commitGap: {
      max: Math.round(max(gaps, "gap")),
      p95: Math.round(percentile(gaps.map((entry) => entry.gap), 95)),
      over50ms: gaps.filter((entry) => entry.gap > 50).length,
      top: topGaps,
    },
    longtask: {
      count: longtasks.length,
      totalMs: Math.round(sum(longtasks, "duration")),
      maxMs: Math.round(max(longtasks, "duration")),
    },
    loaf: {
      count: loaf.length,
      totalScriptMs: Math.round(sum(loaf, "script")),
      totalBlockingMs: Math.round(sum(loaf, "blocking")),
      maxFrameMs: Math.round(max(loaf, "duration")),
      maxScriptMs: Math.round(max(loaf, "script")),
    },
    streaming: {
      loafCount: streamLoaf.length,
      totalScriptMs: Math.round(sum(streamLoaf, "script")),
      maxFrameMs: Math.round(max(streamLoaf, "duration")),
      maxScriptMs: Math.round(max(streamLoaf, "script")),
      blockingMs: Math.round(sum(streamLoaf, "blocking")),
    },
    finalize: {
      frameMs: Math.round(finalizeFrame?.duration ?? 0),
      scriptMs: Math.round(finalizeFrame?.script ?? 0),
      blockingMs: Math.round(finalizeFrame?.blocking ?? 0),
      afterFrames: postFinalize.length,
      afterScriptMs: Math.round(sum(postFinalize, "script")),
      afterMaxFrameMs: Math.round(max(postFinalize, "duration")),
    },
    topFrames,
  };
}

async function main() {
  const perfServer = await startPerfServer();
  const ownNext = process.env.PERF_BASE_URL ? null : startNextServer();

  const consoleErrors = [];
  const pageErrors = [];
  const allConsole = [];
  let browser;

  try {
    await waitForServer(BASE_URL);
    browser = await chromium.launch({
      headless: process.env.PERF_HEADFUL !== "1",
      args: ["--force-device-scale-factor=1"],
    });
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      deviceScaleFactor: 1,
    });
    await context.addInitScript(
      (disable) => {
        window.__PERF_NO_FETCH_PATCH__ = disable;
        window.__PERF_TRACE__ = true;
        window.__PERF_MARKER__ = "PERF_STREAM_END";
      },
      process.env.PERF_NO_FETCH_PATCH === "1",
    );
    await context.addInitScript(INSTRUMENTATION);
    const page = await context.newPage();
    page.on("console", (message) => {
      if (message.type() === "error") consoleErrors.push(message.text());
      if (process.env.PERF_DEBUG === "1") {
        allConsole.push(`${message.type()}: ${message.text()}`.slice(0, 300));
      }
    });
    page.on("pageerror", (error) => pageErrors.push(String(error)));
    page.on("requestfailed", (request) => {
      if (request.url().includes("langgraph") || request.url().includes("/runs")) {
        consoleErrors.push(
          `[requestfailed] ${request.method()} ${request.url()} :: ${request.failure()?.errorText}`,
        );
      }
    });
    page.on("response", (response) => {
      if (response.url().includes("runs/stream")) {
        consoleErrors.push(
          `[response] ${response.status()} ${response.url()}`,
        );
      }
    });

    // Only mock the auxiliary endpoints; LangGraph traffic is left untouched
    // so the SDK reads a real, un-intercepted SSE stream from the mock server.
    await page.route("**/api/models", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ models: [], token_usage: { enabled: false } }),
      }),
    );
    await page.route("**/api/agents", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ agents: [] }),
      }),
    );
    await page.route("**/api/threads/*/suggestions", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ suggestions: [] }),
      }),
    );

    if (process.env.PERF_MINIMAL === "1") {
      const body =
        `event: metadata\ndata: ${JSON.stringify({ run_id: "perf-run-1", thread_id: THREAD_ID })}\n\n` +
        `event: values\ndata: ${JSON.stringify({
          messages: [
            { type: "human", id: "msg-human-1", content: [{ type: "text", text: "Hello" }] },
            { type: "ai", id: "msg-ai-1", content: "Hello from DeerFlow!" },
          ],
        })}\n\n` +
        `event: end\ndata: {}\n\n`;
      await page.route(/\/runs\/stream(\?|$)/, (route) =>
        route.fulfill({ status: 200, contentType: "text/event-stream", body }),
      );
    } else if (process.env.PERF_WHOLE === "1") {
      await page.route(/\/runs\/stream(\?|$)/, (route) =>
        route.fulfill({
          status: 200,
          contentType: "text/event-stream",
          body: buildSseBody(),
        }),
      );
    }

    const targetPath =
      process.env.PERF_NEW_THREAD === "1"
        ? "/workspace/chats/new"
        : `/workspace/chats/${THREAD_ID}`;
    await page.goto(`${BASE_URL}${targetPath}`, {
      waitUntil: "domcontentloaded",
      timeout: 60_000,
    });

    const textarea = page.locator("textarea").first();
    if (process.env.PERF_DEBUG === "1") {
      await page.waitForTimeout(2000);
      console.log("[debug] url:", page.url());
      const bodyText = await page.evaluate(() =>
        document.body.innerText.slice(0, 600),
      );
      console.log("[debug] body:", bodyText);
      console.log("[debug] consoleErrors:", consoleErrors.slice(0, 10));
      console.log("[debug] pageErrors:", pageErrors.slice(0, 10));
    }
    await textarea.waitFor({ state: "visible", timeout: 30_000 });
    // Let history finish loading before the streamed reply starts.
    await page.waitForTimeout(1500);

    const runs = Math.max(1, Number(process.env.PERF_RUNS ?? 1));
    const summaries = [];
    for (let runIndex = 0; runIndex < runs; runIndex += 1) {
      if (runIndex > 0) {
        resetPerfState();
        await page.reload({ waitUntil: "domcontentloaded" });
        await textarea.waitFor({ state: "visible", timeout: 30_000 });
        await page.waitForTimeout(1500);
      }
      await textarea.fill("请给我一段长回复，用于压测流式渲染性能");
      await page.evaluate(() => window.__PERF_RESET__());
      await textarea.press("Enter");

      if (process.env.PERF_DEBUG === "1") {
        await page.waitForTimeout(15000);
        const tail = await page.evaluate(() =>
          document.body.innerText.slice(-500),
        );
        console.log("[debug] body tail:", tail);
        const perfNow = await page.evaluate(() => ({
          commits: window.__PERF__?.commits.length,
          mutations: window.__PERF__?.mutations,
          stream: window.__PERF__?.stream,
          hasMarker: document.body.innerText.includes("PERF_STREAM_END"),
        }));
        console.log("[debug] perf:", perfNow);
        console.log("[debug] net:", consoleErrors.slice(0, 15));
        console.log("[debug] console:", allConsole.slice(-25));
        console.log("[debug] pageErrors:", pageErrors.slice(0, 10));
        const samples = await page.evaluate(() => window.__PERF__?.samples ?? []);
        console.log(
          "[debug] samples(t,textLen,commits):",
          JSON.stringify(samples.slice(0, 40)),
        );
        await page.screenshot({
          path: path.join(__dirname, `perf-${LABEL}-debug.png`),
        });
      }

      await page.waitForFunction(
        (marker) => document.body.textContent?.includes(marker),
        FINAL_MARKER,
        { polling: 100, timeout: 120_000 },
      );
      const tEnd = await page.evaluate(
        () => window.__PERF__?.markerAt || performance.now(),
      );

      // Let the post-stream markdown parse / shiki / mermaid work finish.
      await page.waitForTimeout(2500);
      const raw = await page.evaluate(() => window.__PERF_DUMP__());
      summaries.push(summarize(raw, tEnd));
    }
    await page.screenshot({ path: path.join(__dirname, `perf-${LABEL}.png`) });

    if (process.env.PERF_REGRESSION === "1") {
      const checks = [];
      const record = (name, pass, detail = "") =>
        checks.push({ name, pass, detail });

      const codeBlocks = await page.locator("pre code").count();
      record("markdown 代码块已高亮渲染", codeBlocks > 0, `pre code=${codeBlocks}`);
      const toolCardVisible = await page
        .getByText(/在网络上搜索|web_search/)
        .first()
        .isVisible()
        .catch(() => false);
      record("工具调用卡片可见", toolCardVisible);

      // 滚动到本次回复开头（h2 “压测回复”），确认标题/表格/工具卡片渲染
      const heading = page.getByRole("heading", { name: "压测回复" }).first();
      const headingVisible = await heading.isVisible().catch(() => false);
      record("markdown 标题已解析", headingVisible);
      if (headingVisible) {
        await heading.scrollIntoViewIfNeeded();
        await page.waitForTimeout(600);
      }
      await page.screenshot({
        path: path.join(__dirname, `perf-${LABEL}-top.png`),
      });
      const markerCount = await page.evaluate(
        () => (document.body.textContent?.match(/PERF_STREAM_END/g) ?? []).length,
      );
      record("流式结束后完整文本仍在（memo 未冻结视图）", markerCount > 0);

      // 停止生成：流式过程中回车 = onStop
      await textarea.fill("再来一段");
      await textarea.press("Enter");
      await page.waitForTimeout(1500);
      const lenBeforeStop = await page.evaluate(
        () => document.body.textContent?.length ?? 0,
      );
      await textarea.press("Enter");
      await page.waitForTimeout(1500);
      const lenAfterStop = await page.evaluate(
        () => document.body.textContent?.length ?? 0,
      );
      await page.waitForTimeout(1500);
      const lenSettled = await page.evaluate(
        () => document.body.textContent?.length ?? 0,
      );
      record(
        "停止生成后不再增长",
        Math.abs(lenSettled - lenAfterStop) <= 20,
        `${lenBeforeStop} -> ${lenAfterStop} -> ${lenSettled}`,
      );

      // 深色模式：切换后消息仍然可见（memo 不应阻塞主题/重建）
      await page.evaluate(() => {
        localStorage.setItem("theme", "dark");
      });
      await page.reload({ waitUntil: "domcontentloaded" });
      await page.waitForTimeout(2000);
      const darkText = await page.evaluate(
        () => document.body.textContent?.includes("PERF_STREAM_END") ?? false,
      );
      const isDark = await page.evaluate(() =>
        document.documentElement.classList.contains("dark"),
      );
      record("深色模式切换后消息仍渲染", darkText, `darkClass=${isDark}`);

      const historyCount = await page.evaluate(
        () => (document.body.textContent?.match(/重复说明/g) ?? []).length,
      );
      record("历史消息仍可见", historyCount >= 10, `历史回答=${historyCount}`);

      console.log("\n=== REGRESSION CHECKS ===");
      for (const check of checks) {
        console.log(
          `${check.pass ? "PASS" : "FAIL"}  ${check.name}${check.detail ? ` (${check.detail})` : ""}`,
        );
      }
      await page.screenshot({
        path: path.join(__dirname, `perf-${LABEL}-regression.png`),
      });
    }

    console.log(`\n=== PERF RESULT (${LABEL}) ===`);
    for (const summary of summaries) console.log(JSON.stringify(summary));
    if (summaries.length > 1) {
      const median = (key) => {
        const values = summaries
          .map((summary) => key(summary))
          .sort((a, b) => a - b);
        return values[Math.floor(values.length / 2)];
      };
      console.log(
        `\n=== PERF MEDIAN (${LABEL}, n=${summaries.length}) ===`,
      );
      console.log(
        JSON.stringify({
          commits: median((s) => s.commits),
          maxCommitGapMs: median((s) => s.commitGap.max),
          gapOver50ms: median((s) => s.commitGap.over50ms),
          longtaskCount: median((s) => s.longtask.count),
          longtaskTotalMs: median((s) => s.longtask.totalMs),
          longtaskMaxMs: median((s) => s.longtask.maxMs),
          loafTotalScriptMs: median((s) => s.loaf.totalScriptMs),
          loafMaxFrameMs: median((s) => s.loaf.maxFrameMs),
          streamingScriptMs: median((s) => s.streaming.totalScriptMs),
          streamingMaxFrameMs: median((s) => s.streaming.maxFrameMs),
          finalizeFrameMs: median((s) => s.finalize.frameMs),
          finalizeScriptMs: median((s) => s.finalize.scriptMs),
          finalizeAfterScriptMs: median((s) => s.finalize.afterScriptMs),
        }),
      );
    }
    if (consoleErrors.length > 0) {
      console.log(`\n[console errors] ${consoleErrors.length}`);
      for (const error of consoleErrors.slice(0, 10)) console.log(` - ${error}`);
    }
    if (pageErrors.length > 0) {
      console.log(`\n[page errors] ${pageErrors.length}`);
      for (const error of pageErrors.slice(0, 10)) console.log(` - ${error}`);
    }
  } finally {
    if (browser) await browser.close();
    perfServer.close();
    if (ownNext) ownNext.kill();
  }
}

main().catch(async (error) => {
  console.error(error);
  process.exitCode = 1;
});
