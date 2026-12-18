import type { Element, ElementContent, Root, RootContent } from "hast";
import { expect, test } from "vitest";

import { rehypeEscapeUnknownTags } from "@/core/rehype";

const DANGEROUS_TAGS = [
  "iframe",
  "object",
  "embed",
  "script",
  "style",
  "form",
  "input",
  "button",
  "textarea",
  "meta",
  "link",
  "base",
] as const;

type AnyNode = Root | RootContent;

function element(
  tagName: string,
  properties: Element["properties"] = {},
  children: ElementContent[] = [],
): Element {
  return { type: "element", tagName, properties, children };
}

function text(value: string): ElementContent {
  return { type: "text", value };
}

function collectTags(node: AnyNode): string[] {
  if (node.type === "element") {
    return [node.tagName, ...node.children.flatMap(collectTags)];
  }
  if (node.type === "root") {
    return node.children.flatMap(collectTags);
  }
  return [];
}

function collectPropertyNames(node: AnyNode): string[] {
  if (node.type === "element") {
    return [
      ...Object.keys(node.properties ?? {}),
      ...node.children.flatMap(collectPropertyNames),
    ];
  }
  if (node.type === "root") {
    return node.children.flatMap(collectPropertyNames);
  }
  return [];
}

function collectText(node: AnyNode): string {
  if (node.type === "text" || node.type === "raw") {
    return node.value;
  }
  if (node.type === "element" || node.type === "root") {
    return node.children.map(collectText).join("");
  }
  return "";
}

function run(tree: Root): Root {
  rehypeEscapeUnknownTags()(tree);
  return tree;
}

test("dangerous browser tags are downgraded to text", () => {
  const tree: Root = {
    type: "root",
    children: DANGEROUS_TAGS.map((tagName) =>
      element(tagName, { id: `probe-${tagName}` }, [text("inner")]),
    ),
  };

  run(tree);

  const tags = collectTags(tree);
  for (const tagName of DANGEROUS_TAGS) {
    expect(tags).not.toContain(tagName);
  }
  expect(tree.children.every((child) => child.type === "text")).toBe(true);
  expect(collectText(tree)).toContain("<iframe");
});

test("iframe srcdoc never survives as a DOM attribute", () => {
  const tree: Root = {
    type: "root",
    children: [
      element("p", {}, [
        element("iframe", { srcdoc: "<script>alert(1)</script>" }),
      ]),
    ],
  };

  run(tree);

  expect(collectTags(tree)).not.toContain("iframe");
  expect(collectPropertyNames(tree)).not.toContain("srcdoc");
  expect(collectText(tree)).toContain("<iframe");
});

test("script inside svg is downgraded as well", () => {
  const tree: Root = {
    type: "root",
    children: [
      element("svg", {}, [
        element("circle", { r: 4 }),
        element("script", {}, [text("alert(1)")]),
      ]),
    ],
  };

  run(tree);

  const tags = collectTags(tree);
  expect(tags).toContain("svg");
  expect(tags).toContain("circle");
  expect(tags).not.toContain("script");
});

test("common inline and block tags keep rendering as elements", () => {
  const tree: Root = {
    type: "root",
    children: [
      element("details", {}, [
        element("summary", {}, [text("More")]),
        text("hidden body"),
      ]),
      element("br"),
      element("b", {}, [text("bold")]),
      element("strong", {}, [text("markdown bold")]),
      element("table", {}, [
        element("tbody", {}, [
          element("tr", {}, [element("td", {}, [text("cell")])]),
        ]),
      ]),
    ],
  };

  run(tree);

  const tags = collectTags(tree);
  for (const tagName of [
    "details",
    "summary",
    "br",
    "b",
    "strong",
    "table",
    "tbody",
    "tr",
    "td",
  ]) {
    expect(tags).toContain(tagName);
  }
});
