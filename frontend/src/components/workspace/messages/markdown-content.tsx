"use client";

import { useMemo } from "react";
import type { AnchorHTMLAttributes } from "react";

import {
  MessageResponse,
  type MessageResponseProps,
} from "@/components/ai-elements/message";
import { preprocessMarkdown } from "@/core/utils/markdown";
import { untrustedMarkdownPlugins } from "@/core/streamdown";
import { cn } from "@/lib/utils";

import { CitationLink } from "../citations/citation-link";
import { applyRenderableLengthCap } from "./markdown-length-cap";

function isExternalUrl(href: string | undefined): boolean {
  return !!href && /^https?:\/\//.test(href);
}

export type MarkdownContentProps = {
  content: string;
  isLoading: boolean;
  rehypePlugins: MessageResponseProps["rehypePlugins"];
  className?: string;
  remarkPlugins?: MessageResponseProps["remarkPlugins"];
  components?: MessageResponseProps["components"];
};

/** Renders markdown content. */
export function MarkdownContent({
  content,
  isLoading,
  rehypePlugins,
  className,
  remarkPlugins = untrustedMarkdownPlugins.remarkPlugins,
  components: componentsFromProps,
}: MarkdownContentProps) {
  const processedContent = useMemo(() => {
    // 流式期间下面会直接渲染原始文本，预处理结果会被丢弃。全文正则
    // （collapseRepeatedPatterns 等）随 content 增长是 O(len)，每个 chunk
    // 跑一遍纯属浪费，故在 loading 时直接跳过。
    if (isLoading) {
      // 长度上限依然生效：模型退化时可能生成数万字的重复文本，
      // 流式阶段正是最需要止损的时候。截断不需要正则，只做切片。
      return applyRenderableLengthCap(content);
    }
    return applyRenderableLengthCap(preprocessMarkdown(content));
  }, [content, isLoading]);

  const components = useMemo(() => {
    return {
      a: (props: AnchorHTMLAttributes<HTMLAnchorElement>) => {
        if (typeof props.children === "string") {
          const match = /^citation:(.+)$/.exec(props.children);
          if (match) {
            const [, text] = match;
            return <CitationLink {...props}>{text}</CitationLink>;
          }
        }
        const { className, target, rel, ...rest } = props;
        const external = isExternalUrl(props.href);
        return (
          <a
            {...rest}
            className={cn(
              "text-primary decoration-primary/30 hover:decoration-primary/60 underline underline-offset-2 transition-colors",
              className,
            )}
            target={target ?? (external ? "_blank" : undefined)}
            rel={rel ?? (external ? "noopener noreferrer" : undefined)}
          />
        );
      },
      ...componentsFromProps,
    };
  }, [componentsFromProps]);

  if (!content) return null;

  // 流式期间跳过 markdown 解析（remark+rehype 同步执行会阻塞主线程，
  // 导致 token 累积后一次性渲染，用户看不到逐 token 增长）。
  // 直接用原始文本 + whitespace-pre-wrap 显示，React 文本节点更新是 O(1)。
  // 流式结束后切换回 Streamdown 渲染完整 markdown 格式。
  if (isLoading) {
    return (
      <div
        className={cn(
          // 流式分支没有 markdown 分支的 `size-full`，必须显式占满宽度：
          // 父级气泡默认是 `w-fit`（message.tsx），一旦 w-full 覆盖失效，
          // `whitespace-pre-wrap` 会按最长行收缩成一条窄列。
          "w-full min-w-0 whitespace-pre-wrap break-words",
          className,
        )}
      >
        {processedContent}
      </div>
    );
  }

  return (
    <MessageResponse
      className={className}
      remarkPlugins={remarkPlugins}
      rehypePlugins={rehypePlugins}
      components={components}
    >
      {processedContent}
    </MessageResponse>
  );
}
