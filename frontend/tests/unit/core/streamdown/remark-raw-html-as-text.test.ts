import { expect, test } from "vitest";

import { remarkRawHtmlAsText } from "@/core/streamdown/remark-raw-html-as-text";
import {
  humanMessagePlugins,
  reasoningPlugins,
  untrustedMarkdownPlugins,
} from "@/core/streamdown/plugins";

interface TestNode {
  type: string;
  value?: string;
  children?: TestNode[];
}

function htmlTree(): TestNode {
  return {
    type: "root",
    children: [
      {
        type: "paragraph",
        children: [{ type: "html", value: "<img src=x onerror=alert(1)>" }],
      },
      {
        type: "html",
        value: "<script>alert(2)</script>",
      },
      {
        type: "paragraph",
        children: [{ type: "text", value: "plain" }],
      },
    ],
  };
}

test("raw HTML nodes become text nodes", () => {
  const tree = htmlTree();
  remarkRawHtmlAsText()(tree as never);

  const paragraph = tree.children?.[0];
  expect(paragraph?.children?.[0]?.type).toBe("text");
  expect(paragraph?.children?.[0]?.value).toBe("<img src=x onerror=alert(1)>");
  expect(tree.children?.[1]?.type).toBe("text");
  expect(tree.children?.[1]?.value).toBe("<script>alert(2)</script>");
  expect(tree.children?.[2]?.children?.[0]?.value).toBe("plain");
});

test("the untrusted plugin lists keep raw HTML visible as text", () => {
  expect(untrustedMarkdownPlugins.remarkPlugins).toContain(remarkRawHtmlAsText);
  expect(reasoningPlugins.remarkPlugins).toContain(remarkRawHtmlAsText);
  expect(humanMessagePlugins.remarkPlugins).toContain(remarkRawHtmlAsText);
});
