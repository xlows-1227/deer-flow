/**
 * Local fake LangGraph backend used by ./run-perf.mjs.
 *
 * It streams a long assistant reply token-by-token (20ms cadence by default)
 * so the frontend can be profiled without any real backend running.
 *
 * Env knobs:
 *   PERF_PORT           (default 3399)
 *   PERF_CHUNK_DELAY    ms between chunks (default 20)
 *   PERF_CHUNK_SIZE     chars per chunk (default 20)
 *   PERF_TOTAL_CHARS    total reply length (default 5000)
 *   PERF_HISTORY_TURNS  number of historical Q/A pairs (default 10)
 */
import http from "node:http";

const PORT = Number(process.env.PERF_PORT ?? 3399);
const NEXT_PORT = Number(process.env.PERF_NEXT_PORT ?? 3398);
const CHUNK_DELAY = Number(process.env.PERF_CHUNK_DELAY ?? 20);
const CHUNK_SIZE = Number(process.env.PERF_CHUNK_SIZE ?? 20);
const TOTAL_CHARS = Number(process.env.PERF_TOTAL_CHARS ?? 5000);
const HISTORY_TURNS = Number(process.env.PERF_HISTORY_TURNS ?? 10);

export const THREAD_ID = "perf-thread-1";
const RUN_ID = "perf-run-1";
const FINAL_MARKER = "PERF_STREAM_END";

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET,POST,PUT,PATCH,DELETE,OPTIONS",
  "Access-Control-Allow-Headers": "*",
  "Access-Control-Max-Age": "600",
};

function corsHeaders(req) {
  const origin = req.headers.origin;
  if (!origin) return CORS;
  return {
    "Access-Control-Allow-Origin": origin,
    "Access-Control-Allow-Credentials": "true",
    "Access-Control-Allow-Methods": "GET,POST,PUT,PATCH,DELETE,OPTIONS",
    "Access-Control-Allow-Headers":
      req.headers["access-control-request-headers"] ?? "*",
    "Access-Control-Expose-Headers": "*",
    "Access-Control-Max-Age": "600",
  };
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function textOf(index) {
  return `第 ${index} 轮问题：请解释一下向量检索与关键词检索在长文档场景下的差异，以及混合检索的工程实现要点。`;
}

function answerOf(index) {
  const body =
    "混合检索需要在召回阶段同时执行 BM25 词项匹配与向量近邻搜索，再通过归一化与加权融合得到统一排序。" +
    "在长文档场景中，关键词检索对专有名词、编号、错误码非常敏感，而向量检索更擅长语义相近但字面不同的表达。" +
    "工程上通常会把文档先做分块，再把分块结果写入倒排索引与向量库，并在查询侧并行发起两路召回，最后用 RRF 或加权分数融合。";
  return `${body}\n\n重复说明 ${index}：${body}`;
}

/** Historical messages returned by both the SDK history and the runs API. */
export const HISTORY = (() => {
  const messages = [];
  for (let i = 1; i <= HISTORY_TURNS; i += 1) {
    messages.push({
      type: "human",
      id: `hist-human-${i}`,
      content: [{ type: "text", text: textOf(i) }],
      additional_kwargs: { timestamp: `2025-01-01T00:0${i % 10}:00Z` },
    });
    messages.push({
      type: "ai",
      id: `hist-ai-${i}`,
      content: answerOf(i),
      additional_kwargs: { timestamp: `2025-01-01T00:0${i % 10}:30Z` },
    });
  }
  return messages;
})();

const RUNS = (() => {
  const runs = [];
  for (let i = 1; i <= HISTORY_TURNS; i += 1) {
    runs.push({
      run_id: `run-hist-${i}`,
      thread_id: THREAD_ID,
      assistant_id: "lead_agent",
      status: "success",
      metadata: {},
      kwargs: {
        input: { messages: [HISTORY[(i - 1) * 2]] },
      },
      created_at: `2025-01-01T00:0${i % 10}:00Z`,
      updated_at: `2025-01-01T00:0${i % 10}:30Z`,
    });
  }
  return runs;
})();

function runMessages(runId) {
  const index = Number(runId.replace("run-hist-", ""));
  const ai = HISTORY[(index - 1) * 2 + 1];
  return [
    {
      run_id: runId,
      seq: 0,
      content: ai,
      metadata: { caller: "lead_agent" },
      created_at: ai.additional_kwargs.timestamp,
    },
  ];
}

/** Build a ~TOTAL_CHARS reply that contains a heading, a table and a code block. */
function buildReply() {
  const head =
    "## 压测回复\n\n下面是一条用于性能压测的长回复，包含标题、列表、表格与代码块。\n\n" +
    "- 第一点：说明背景\n- 第二点：说明方案\n- 第三点：说明结论\n\n" +
    "| 方案 | 召回率 | 延迟 |\n| --- | --- | --- |\n| BM25 | 0.72 | 12ms |\n| 向量 | 0.81 | 38ms |\n| 混合 | 0.89 | 46ms |\n\n" +
    "```python\ndef hybrid_search(query: str, top_k: int = 10):\n    lexical = bm25.search(query, top_k * 2)\n    dense = vector.search(query, top_k * 2)\n    return rrf_fuse(lexical, dense)[:top_k]\n```\n\n";
  let body = head;
  let i = 0;
  while (body.length < TOTAL_CHARS - 200) {
    i += 1;
    body += `第 ${i} 段：混合检索的融合权重需要按业务调参，常见做法是先做分数归一化，再按 0.4/0.6 加权，最后用交叉编码器重排前 50 条候选。\n\n`;
  }
  return `${body}${FINAL_MARKER}`;
}

export const REPLY = buildReply();
const CHUNKS = (() => {
  const chunks = [];
  for (let i = 0; i < REPLY.length; i += CHUNK_SIZE) {
    chunks.push(REPLY.slice(i, i + CHUNK_SIZE));
  }
  return chunks;
})();

/** Whole (non-incremental) SSE body, for transport diagnostics. */
export function buildSseBody() {
  const events = [];
  const push = (event, data) =>
    events.push(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
  const meta = { langgraph_node: "agent", run_id: RUN_ID };
  const human = {
    type: "human",
    id: "perf-human-1",
    content: [{ type: "text", text: "请给我一段长回复" }],
    additional_kwargs: {},
  };
  push("metadata", { run_id: RUN_ID, thread_id: THREAD_ID });
  push("values", { title: "Perf thread", messages: [...HISTORY, human] });
  push("messages", [
    {
      type: "AIMessageChunk",
      id: "perf-ai-tool-1",
      content: "",
      tool_calls: [
        {
          name: "web_search",
          args: { query: "deer flow 流式渲染性能" },
          id: "perf-call-1",
          type: "tool_call",
        },
      ],
    },
    meta,
  ]);
  push("messages", [
    {
      type: "tool",
      id: "perf-tool-1",
      tool_call_id: "perf-call-1",
      name: "web_search",
      content: JSON.stringify({
        results: [{ url: "https://example.com/a", title: "流式渲染优化实践" }],
      }),
    },
    { langgraph_node: "tools", run_id: RUN_ID },
  ]);
  push("messages", [
    { type: "ai", id: "perf-ai-final-1", content: REPLY },
    meta,
  ]);
  push("end", {});
  return events.join("");
}

function sendJson(res, req, body, status = 200) {
  res.writeHead(status, {
    ...corsHeaders(req),
    "Content-Type": "application/json",
  });
  res.end(JSON.stringify(body));
}

/** Current thread state; grows once a streamed run completes. */
let CURRENT_MESSAGES = HISTORY;

/** Reset the fake thread back to the seeded history (between harness runs). */
export function resetPerfState() {
  CURRENT_MESSAGES = HISTORY;
}

function threadPayload() {
  return {
    thread_id: THREAD_ID,
    created_at: "2025-01-01T00:00:00Z",
    updated_at: "2025-01-01T00:00:00Z",
    metadata: {},
    status: "idle",
    values: { title: "Perf thread", messages: CURRENT_MESSAGES },
  };
}

async function streamReply(res, req, threadId, humanMessage) {
  const toolMessage = {
    type: "tool",
    id: "perf-tool-1",
    tool_call_id: "perf-call-1",
    name: "web_search",
    content: JSON.stringify({
      results: [
        { url: "https://example.com/a", title: "流式渲染优化实践" },
        { url: "https://example.com/b", title: "长文本 Markdown 渲染" },
      ],
    }),
  };
  const toolCallMessage = {
    type: "ai",
    id: "perf-ai-tool-1",
    content: "",
    tool_calls: [
      {
        name: "web_search",
        args: { query: "deer flow 流式渲染性能" },
        id: "perf-call-1",
        type: "tool_call",
      },
    ],
  };
  const finalMessage = {
    type: "ai",
    id: "perf-ai-final-1",
    content: REPLY,
  };
  res.writeHead(200, {
    ...corsHeaders(req),
    "Content-Type": "text/event-stream",
    "Cache-Control": "no-cache, no-transform",
    Connection: "keep-alive",
    "X-Accel-Buffering": "no",
  });
  const send = (event, data) => {
    res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
    if (process.env.PERF_DEBUG === "1") {
      process.stdout.write(
        `[perf] sent ${event} (${JSON.stringify(data).length}b)\n`,
      );
    }
  };
  const meta = { langgraph_node: "agent", run_id: RUN_ID };

  send("metadata", { run_id: RUN_ID, thread_id: threadId });
  send("values", {
    title: "Perf thread",
    messages: [...HISTORY, humanMessage],
  });
  await sleep(30);

  // One tool call round so the processing group + tool card render path runs.
  send("messages", [toolCallMessage, meta]);
  await sleep(30);
  send("messages", [
    toolMessage,
    { langgraph_node: "tools", run_id: RUN_ID },
  ]);
  await sleep(30);

  for (const chunk of CHUNKS) {
    send("messages", [
      { type: "AIMessageChunk", id: "perf-ai-final-1", content: chunk },
      meta,
    ]);
    await sleep(CHUNK_DELAY);
  }
  // The app refetches thread state/history right after `end`; the fake backend
  // must therefore expose the completed turn, otherwise the finished reply is
  // replaced by the (stale) seed history.
  CURRENT_MESSAGES = [
    ...HISTORY,
    humanMessage,
    toolCallMessage,
    toolMessage,
    finalMessage,
  ];
  send("end", {});
  res.end();
}

function readBody(req) {
  return new Promise((resolve) => {
    let raw = "";
    req.on("data", (data) => {
      raw += data;
    });
    req.on("end", () => {
      try {
        resolve(raw ? JSON.parse(raw) : {});
      } catch {
        resolve({});
      }
    });
  });
}

export function createPerfServer() {
  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url ?? "/", `http://127.0.0.1:${PORT}`);
    const path = url.pathname;

    if (req.method === "OPTIONS") {
      res.writeHead(204, corsHeaders(req));
      res.end();
      return;
    }

    // --- LangGraph SDK surface -------------------------------------------
    if (path === "/api/langgraph/threads/search" && req.method === "POST") {
      sendJson(res, req, [threadPayload()]);
      return;
    }
    if (
      (path === "/api/langgraph/threads" || path === "/api/langgraph/threads/") &&
      req.method === "POST"
    ) {
      sendJson(res, req, threadPayload());
      return;
    }
    if (
      /^\/api\/langgraph\/threads\/[^/]+$/.test(path) &&
      req.method === "GET"
    ) {
      sendJson(res, req, threadPayload());
      return;
    }
    if (/^\/api\/langgraph\/threads\/[^/]+\/history$/.test(path)) {
      sendJson(res, req, [
        {
          values: { title: "Perf thread", messages: CURRENT_MESSAGES },
          next: [],
          metadata: {},
          created_at: "2025-01-01T00:00:00Z",
          parent_config: null,
        },
      ]);
      return;
    }
    if (/^\/api\/langgraph\/threads\/[^/]+\/state$/.test(path)) {
      sendJson(res, req, {
        values: { title: "Perf thread", messages: CURRENT_MESSAGES },
        next: [],
        metadata: {},
        created_at: "2025-01-01T00:00:00Z",
      });
      return;
    }
    if (/^\/api\/langgraph\/threads\/[^/]+\/runs$/.test(path)) {
      if (req.method === "GET") {
        sendJson(res, req, []);
        return;
      }
    }
    if (/^\/api\/langgraph\/threads\/[^/]+\/runs\/[^/]+\/cancel$/.test(path)) {
      sendJson(res, req, {});
      return;
    }
    if (
      path === "/api/langgraph/runs/stream" ||
      /^\/api\/langgraph\/threads\/[^/]+\/runs\/stream$/.test(path)
    ) {
      const body = await readBody(req);
      const input = body?.input?.messages?.[0] ?? {
        type: "human",
        id: `perf-human-${Date.now()}`,
        content: [{ type: "text", text: "请给我一段长回复压测" }],
      };
      const human = {
        type: "human",
        id: input.id ?? `perf-human-${Date.now()}`,
        content: input.content ?? [{ type: "text", text: "请给我一段长回复压测" }],
        additional_kwargs: input.additional_kwargs ?? {},
      };
      await streamReply(res, req, THREAD_ID, human);
      return;
    }
    if (/^\/api\/langgraph\/threads\/[^/]+\/runs\/[^/]+\/stream$/.test(path)) {
      // joinStream after a reconnect: replay the final state, nothing to stream.
      res.writeHead(200, {
        ...corsHeaders(req),
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
      });
      res.write(`event: end\ndata: {}\n\n`);
      res.end();
      return;
    }

    // --- App gateway REST surface (history by run) -----------------------
    if (/^\/api\/threads\/[^/]+\/runs$/.test(path) && req.method === "GET") {
      sendJson(res, req, RUNS);
      return;
    }
    if (
      /^\/api\/threads\/[^/]+\/runs\/[^/]+\/messages$/.test(path) &&
      req.method === "GET"
    ) {
      const runId = path.split("/")[5];
      sendJson(res, req, { data: runMessages(runId), has_more: false });
      return;
    }

    // Everything else (page HTML, RSC payloads, static assets) is proxied to
    // the real Next.js server so the browser sees a single same-origin app —
    // no CORS, no buffered cross-origin SSE.
    proxyToNext(req, res);
  });
  return server;
}

function proxyToNext(req, res) {
  const proxyReq = http.request(
    {
      hostname: "127.0.0.1",
      port: NEXT_PORT,
      path: req.url,
      method: req.method,
      headers: req.headers,
    },
    (proxyRes) => {
      res.writeHead(proxyRes.statusCode ?? 502, proxyRes.headers);
      proxyRes.pipe(res);
    },
  );
  proxyReq.on("error", () => {
    res.writeHead(502, { "Content-Type": "text/plain" });
    res.end("perf proxy: Next.js server unavailable");
  });
  req.pipe(proxyReq);
}

export function startPerfServer() {
  return new Promise((resolve) => {
    const server = createPerfServer();
    server.listen(PORT, "127.0.0.1", () => resolve(server));
  });
}

if (import.meta.url === `file://${process.argv[1]?.replace(/\\/g, "/")}`) {
  await startPerfServer();
  console.log(`[perf] mock LangGraph server on http://127.0.0.1:${PORT}`);
}
