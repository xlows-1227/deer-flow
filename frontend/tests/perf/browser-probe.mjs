import { chromium } from "@playwright/test";
import { startPerfServer } from "./perf-server.mjs";

const server = await startPerfServer();
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage();
page.on("console", (m) => console.log("[page]", m.type(), m.text().slice(0, 200)));
await page.goto("http://127.0.0.1:3399/");

const result = await page.evaluate(async () => {
  const res = await fetch(
    "http://127.0.0.1:3399/api/langgraph/threads/perf-thread-1/runs/stream",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ input: { messages: [] } }),
    },
  );
  const info = { status: res.status, ct: res.headers.get("content-type"), chunks: 0, bytes: 0, events: 0, firstAt: 0, lastAt: 0, sample: "" };
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    info.chunks += 1;
    info.bytes += value.length;
    info.firstAt ||= performance.now();
    info.lastAt = performance.now();
    const text = decoder.decode(value, { stream: true });
    info.events += (text.match(/^event: /gm) ?? []).length;
    if (!info.sample) info.sample = text.slice(0, 80);
  }
  return info;
});

console.log(result);
await browser.close();
server.close();
