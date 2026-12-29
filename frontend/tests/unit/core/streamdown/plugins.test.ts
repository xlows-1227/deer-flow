import rehypeRaw from "rehype-raw";
import { expect, test } from "vitest";

import {
  humanMessagePlugins,
  reasoningPlugins,
  streamdownPluginsWithWordAnimation,
  untrustedMarkdownPlugins,
} from "@/core/streamdown/plugins";
import { remarkRawHtmlAsText } from "@/core/streamdown/remark-raw-html-as-text";

interface MarkdownNode {
  type: string;
  value?: string;
  children?: MarkdownNode[];
}

const pluginSets = [
  ["untrustedMarkdownPlugins", untrustedMarkdownPlugins],
  ["reasoningPlugins", reasoningPlugins],
  ["streamdownPluginsWithWordAnimation", streamdownPluginsWithWordAnimation],
  ["humanMessagePlugins", humanMessagePlugins],
] as const;

function runRemarkStage(markdown: string): MarkdownNode {
  const tree: MarkdownNode = {
    type: "root",
    children: [{ type: "paragraph", children: [{ type: "html", value: markdown }] }],
  };
  remarkRawHtmlAsText()(tree);
  return tree;
}

test("untrustedMarkdownPlugins does not parse raw HTML", () => {
  const flat = untrustedMarkdownPlugins.rehypePlugins?.flat();
  expect(flat).not.toContain(rehypeRaw);
});

test("reasoningPlugins does not include rehypeRaw", () => {
  const flat = reasoningPlugins.rehypePlugins?.flat();
  expect(flat).not.toContain(rehypeRaw);
});

test("no rehype plugin parses raw HTML back into elements", () => {
  for (const [name, plugins] of pluginSets) {
    const flat = (plugins.rehypePlugins ?? []).flat();
    for (const plugin of flat) {
      const label = typeof plugin === "function" ? plugin.name : "anonymous";
      expect(label.toLowerCase(), `${name} must not use a raw-HTML parser`).not.toContain("raw");
    }
  }
});

test("every remark list neutralises raw HTML before the hast stage", () => {
  for (const [name, plugins] of pluginSets) {
    const remarkPlugins = (plugins.remarkPlugins ?? []).flat();
    expect(remarkPlugins, `${name} must run the raw-HTML remark plugin`).toContain(remarkRawHtmlAsText);
  }
});

test("raw HTML is rendered as inert text instead of an element", () => {
  const tree = runRemarkStage("<script>alert(1)</script><img src=x onerror=alert(1)>");

  const paragraph = tree.children?.[0];
  const child = paragraph?.children?.[0];
  expect(child?.type).toBe("text");
  expect(child?.value).toContain("<script>alert(1)</script>");
  expect(child?.value).toContain("<img src=x onerror=alert(1)>");
});
