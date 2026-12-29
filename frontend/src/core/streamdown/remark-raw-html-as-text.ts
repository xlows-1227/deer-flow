/**
 * Remark plugin that keeps raw HTML visible as literal text.
 *
 * The untrusted markdown pipeline deliberately runs without `rehype-raw`, so
 * `<script>`, event handlers and `javascript:` links never reach the DOM.
 * Without this plugin the mdast `html` nodes are dropped entirely, which
 * silently deletes the content of documents that legitimately contain HTML.
 *
 * Converting every `html` node into a `text` node keeps the source visible
 * while staying inert: the serializer escapes the text, so the browser shows
 * the markup instead of executing it.
 */

interface MarkdownNode {
  type: string;
  value?: string;
  children?: MarkdownNode[];
}

function replaceRawHtmlNodes(node: MarkdownNode): void {
  if (!node.children) return;
  const children: MarkdownNode[] = [];
  for (const child of node.children) {
    if (child.type === "html") {
      children.push({ type: "text", value: child.value ?? "" });
      continue;
    }
    replaceRawHtmlNodes(child);
    children.push(child);
  }
  node.children = children;
}

export function remarkRawHtmlAsText(): (tree: MarkdownNode) => void {
  return (tree: MarkdownNode) => {
    replaceRawHtmlNodes(tree);
  };
}
