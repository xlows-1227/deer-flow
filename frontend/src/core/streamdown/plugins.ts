import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import type { StreamdownProps } from "streamdown";

import {
  rehypeSplitWordsIntoSpans,
  rehypeStripBlockWhitespace,
} from "../rehype";
import { remarkRawHtmlAsText } from "./remark-raw-html-as-text";

/**
 * Plugins for content that the agent, an uploaded file, or a sandbox artifact
 * can write (skill files, generated documents, memory markdown, ...).
 *
 * `rehype-raw` is deliberately absent: without it the markdown pipeline drops
 * raw HTML nodes, so `<script>`, `<iframe srcdoc="...">`, event handlers and
 * `javascript:` links in the source never reach the DOM. Streamdown's default
 * plugin list does include `rehype-raw`, so every Streamdown call site must
 * spread this object instead of relying on defaults.
 *
 * Chat messages are the only place that renders inline HTML on purpose; they
 * build their own plugin list (with `rehype-raw` + `rehypeEscapeUnknownTags`)
 * in `components/workspace/messages/message-list-item.tsx`.
 */
export const untrustedMarkdownPlugins = {
  remarkPlugins: [
    remarkGfm,
    [remarkMath, { singleDollarTextMath: true }],
    // Raw HTML is shown as literal text instead of disappearing.
    remarkRawHtmlAsText,
  ] as unknown as StreamdownProps["remarkPlugins"],
  rehypePlugins: [
    [rehypeKatex, { output: "html" }],
    rehypeStripBlockWhitespace,
  ] as StreamdownProps["rehypePlugins"],
};

export const streamdownPluginsWithWordAnimation = {
  remarkPlugins: [
    remarkGfm,
    [remarkMath, { singleDollarTextMath: true }],
    remarkRawHtmlAsText,
  ] as unknown as StreamdownProps["remarkPlugins"],
  rehypePlugins: [
    [rehypeKatex, { output: "html" }],
    rehypeSplitWordsIntoSpans,
    rehypeStripBlockWhitespace,
  ] as StreamdownProps["rehypePlugins"],
};

// Plugins for reasoning/thinking content — same safe set as untrusted content,
// to prevent LLM-hallucinated HTML tags (e.g. <simd>) from being rendered as
// DOM elements.
export const reasoningPlugins = untrustedMarkdownPlugins;

// Plugins for human messages - no autolink to prevent URL bleeding into adjacent text
export const humanMessagePlugins = {
  remarkPlugins: [
    // Use remark-gfm without autolink literals by not including it
    // Only include math support for human messages
    [remarkMath, { singleDollarTextMath: true }],
    remarkRawHtmlAsText,
  ] as unknown as StreamdownProps["remarkPlugins"],
  rehypePlugins: [
    [rehypeKatex, { output: "html" }],
  ] as StreamdownProps["rehypePlugins"],
};
