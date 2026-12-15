import { Client } from "@langchain/langgraph-sdk/client";

const client = new Client({ apiUrl: "http://127.0.0.1:3399/api/langgraph" });
let count = 0;
const started = Date.now();
try {
  const stream = client.runs.stream("perf-thread-1", "lead_agent", {
    input: { messages: [{ type: "human", content: "hi" }] },
    streamMode: ["values", "messages", "custom"],
  });
  for await (const event of stream) {
    count += 1;
    if (count < 6 || event.event === "end") {
      console.log(event.event, JSON.stringify(event.data).slice(0, 120));
    }
  }
  console.log("events:", count, "elapsed:", Date.now() - started);
} catch (error) {
  console.error("SDK STREAM ERROR", error);
}
