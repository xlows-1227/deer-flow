import type { Message } from "@langchain/langgraph-sdk";
import type { BaseStream } from "@langchain/langgraph-sdk/react";
import { ChevronUpIcon, Loader2Icon } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, memo } from "react";

import {
  Conversation,
  ConversationContent,
} from "@/components/ai-elements/conversation";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/core/i18n/hooks";
import {
  extractMessageChoiceOptions,
  type MessageChoiceOptions as ParsedMessageChoiceOptions,
} from "@/core/messages/choice-options";
import {
  buildTokenDebugSteps,
  type TokenUsageInlineMode,
} from "@/core/messages/usage-model";
import {
  detectToolOmissions,
  extractContentFromMessage,
  extractPresentFilesFromMessage,
  extractTextFromMessage,
  formatMessageTime,
  getAssistantTurnCopyData,
  getAssistantTurnUsageMessages,
  getMessageGroupRenderKey,
  getMessageGroups,
  getMessageRenderKey,
  getMessageTimestamp,
  getToolCalls,
  hasContent,
  hasPresentFiles,
  hasReasoning,
  hasToolCalls,
  isAiMessage,
} from "@/core/messages/utils";
import { useRehypeSplitWordsIntoSpans } from "@/core/rehype";
import type { Subtask } from "@/core/tasks";
import { useUpdateSubtask } from "@/core/tasks/context";
import { parseSubtaskResult } from "@/core/tasks/subtask-result";
import type { AgentThreadState } from "@/core/threads";
import { cn } from "@/lib/utils";

import { ArtifactFileList } from "../artifacts/artifact-file-list";
import { CopyButton } from "../copy-button";
import { StreamingIndicator } from "../streaming-indicator";

import { MarkdownContent } from "./markdown-content";
import { MessageChoiceOptions } from "./message-choice-options";
import { MessageGroup } from "./message-group";
import { MessageListItem } from "./message-list-item";
import {
  MessageTokenUsageDebugList,
  MessageTokenUsageList,
} from "./message-token-usage";
import { MessageListSkeleton } from "./skeleton";
import { SubtaskCard } from "./subtask-card";

export const MESSAGE_LIST_DEFAULT_PADDING_BOTTOM = 24;

const LOAD_MORE_HISTORY_THROTTLE_MS = 1200;

function LoadMoreHistoryIndicator({
  isLoading,
  hasMore,
  loadMore,
}: {
  isLoading?: boolean;
  hasMore?: boolean;
  loadMore?: () => void;
}) {
  const { t } = useI18n();
  const sentinelRef = useRef<HTMLDivElement | null>(null);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastLoadRef = useRef(0);

  const throttledLoadMore = useCallback(() => {
    if (!hasMore || isLoading) {
      return;
    }

    const now = Date.now();
    const remaining =
      LOAD_MORE_HISTORY_THROTTLE_MS - (now - lastLoadRef.current);

    if (remaining <= 0) {
      lastLoadRef.current = now;
      loadMore?.();
      return;
    }

    if (timeoutRef.current) {
      return;
    }

    timeoutRef.current = setTimeout(() => {
      timeoutRef.current = null;
      if (!hasMore || isLoading) {
        return;
      }
      lastLoadRef.current = Date.now();
      loadMore?.();
    }, remaining);
  }, [hasMore, isLoading, loadMore]);

  useEffect(() => {
    const element = sentinelRef.current;
    if (!element || !hasMore) {
      return;
    }

    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry?.isIntersecting) {
          throttledLoadMore();
        }
      },
      {
        rootMargin: "120px 0px 0px 0px",
      },
    );

    observer.observe(element);

    return () => {
      observer.disconnect();
    };
  }, [hasMore, throttledLoadMore]);

  useEffect(() => {
    return () => {
      if (timeoutRef.current) {
        clearTimeout(timeoutRef.current);
      }
    };
  }, []);

  if (!hasMore && !isLoading) {
    return null;
  }

  return (
    <div ref={sentinelRef} className="flex w-full justify-center">
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="text-muted-foreground hover:text-foreground rounded-full px-3"
        disabled={(isLoading ?? false) || !hasMore}
        onClick={throttledLoadMore}
      >
        {isLoading ? (
          <>
            <Loader2Icon className="mr-2 size-4 animate-spin" />
            {t.common.loading}
          </>
        ) : (
          <>
            <ChevronUpIcon className="mr-2 size-4" />
            {t.common.loadMore}
          </>
        )}
      </Button>
    </div>
  );
}

export function MessageList_({
  className,
  threadId,
  thread,
  paddingBottom = MESSAGE_LIST_DEFAULT_PADDING_BOTTOM,
  tokenUsageInlineMode = "off",
  hasMoreHistory,
  loadMoreHistory,
  isHistoryLoading,
  onChoiceSelect,
}: {
  className?: string;
  threadId: string;
  thread: BaseStream<AgentThreadState>;
  paddingBottom?: number;
  tokenUsageInlineMode?: TokenUsageInlineMode;
  hasMoreHistory?: boolean;
  loadMoreHistory?: () => void;
  isHistoryLoading?: boolean;
  onChoiceSelect?: (choice: string) => void;
}) {
  const { t } = useI18n();
  const rehypePlugins = useRehypeSplitWordsIntoSpans(thread.isLoading);
  const updateSubtask = useUpdateSubtask();
  const messages = thread.messages;
  // 分组是 O(n) 且依赖全文；仅在 messages 引用变化时重算。流式期间
  // messages 会被节流快照替换（见 useThreadStream），因此不会每 token 跑。
  const groupedMessages = useMemo(
    () => getMessageGroups(messages),
    [messages],
  );
  const lastGroup = groupedMessages[groupedMessages.length - 1];
  const parsedChoicesByGroupId = useMemo(() => {
    const parsed = new Map<string, ParsedMessageChoiceOptions>();

    for (const group of groupedMessages) {
      if (group.type !== "assistant:clarification" || !group.id) {
        continue;
      }
      const message = group.messages[0];
      if (!message || !hasContent(message)) {
        continue;
      }
      const choices = extractMessageChoiceOptions(
        extractContentFromMessage(message),
      );
      if (choices) {
        parsed.set(group.id, choices);
      }
    }

    return parsed;
  }, [groupedMessages]);
  const activeChoiceGroupId = useMemo(() => {
    if (thread.isLoading || !onChoiceSelect) {
      return null;
    }

    for (let index = groupedMessages.length - 1; index >= 0; index -= 1) {
      const group = groupedMessages[index];
      if (!group) {
        continue;
      }
      if (group.type === "human") {
        return null;
      }
      if (group.id && parsedChoicesByGroupId.has(group.id)) {
        return group.id;
      }
    }

    return null;
  }, [
    groupedMessages,
    onChoiceSelect,
    parsedChoicesByGroupId,
    thread.isLoading,
  ]);
  const turnUsageMessagesByGroupIndex = useMemo(
    () => getAssistantTurnUsageMessages(groupedMessages),
    [groupedMessages],
  );
  // 仅在 “step_debug” 模式下需要；默认 off 时避免每帧遍历消息构建步骤。
  const tokenDebugSteps = useMemo(
    () =>
      tokenUsageInlineMode === "step_debug"
        ? buildTokenDebugSteps(messages, t)
        : [],
    [messages, t, tokenUsageInlineMode],
  );

  const renderAssistantCopyButton = useCallback(
    (messages: Message[], isStreaming: boolean) => {
      const clipboardData = getAssistantTurnCopyData(messages, { isStreaming });

      if (!clipboardData) {
        return null;
      }

      return (
        <div className="ml-auto flex shrink-0 justify-start opacity-0 transition-opacity delay-150 duration-200 group-focus-within/assistant-turn:opacity-100 group-hover/assistant-turn:opacity-100">
          <CopyButton clipboardData={clipboardData} />
        </div>
      );
    },
    [],
  );

  const [timestampMap, setTimestampMap] = useState<Map<string, string>>(
    new Map(),
  );

  // NOTE: We intentionally do NOT fallback to new Date() when a message
  // lacks a backend timestamp.  The previous code did `new Date().toISOString()`
  // which caused timestamps to change on EVERY page refresh (because useState
  // resets to empty Map, then useEffect re-fills with "now").  Showing a blank
  // is vastly preferable to showing a constantly-changing fake time.
  const timestampScanKeyRef = useRef("");
  // 消息对象 → 预计算的工具名（WeakMap：消息被替换后自动回收）
  const toolNamesCacheRef = useRef(new WeakMap<Message, string[][] | null>());
  useEffect(() => {
    // 流式期间 groupedMessages 每次快照都会变，但 AI 分组 id 基本不变；
    // 先用轻量签名短路，避免每个快照都全量扫描分组。
    const scanKey = groupedMessages
      .map((group) => (group.type === "assistant" ? group.id ?? "" : ""))
      .join("|");
    if (scanKey === timestampScanKeyRef.current) return;
    timestampScanKeyRef.current = scanKey;
    setTimestampMap((prev) => {
      let changed = false;
      const next = new Map(prev);
      for (const group of groupedMessages) {
        if (group.type !== "assistant") continue;
        const aiMessage = group.messages.find((m) => m.type === "ai");
        const backendTimestamp = formatMessageTime(
          getMessageTimestamp(aiMessage ?? group.messages[0]!),
        );
        // Only fill when we somehow DO have a valid timestamp to persist
        // across re-renders — do NOT synthesize with new Date().
        if (backendTimestamp && group.id && !next.has(group.id)) {
          next.set(group.id, backendTimestamp);
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [groupedMessages]);

  // Sync subagent task states from the rendered message groups.  Keeping this
  // in an effect avoids calling setState while rendering.
  const subtaskSyncKeyRef = useRef("");
  useEffect(() => {
    const tasksToUpdate: Subtask[] = [];
    for (const group of groupedMessages) {
      if (group.type !== "assistant:subagent") continue;
      for (const message of group.messages) {
        if (isAiMessage(message)) {
          for (const toolCall of getToolCalls(message)) {
            if (toolCall.name === "task") {
              const args = toolCall.args as { subagent_type: string; description: string; prompt: string };
              tasksToUpdate.push({
                id: toolCall.id!,
                subagent_type: args.subagent_type,
                description: args.description,
                prompt: args.prompt,
                status: "in_progress",
              });
            }
          }
        } else if (message.type === "tool") {
          const taskId = message.tool_call_id;
          if (taskId) {
            const parsed = parseSubtaskResult(extractTextFromMessage(message));
            tasksToUpdate.push({ id: taskId, ...parsed } as Subtask);
          }
        }
      }
    }
    // 同上：签名不变就不要每帧写 context（会连锁触发大量订阅者重渲染）。
    const syncKey = tasksToUpdate
      .map((task) => `${task.id}:${task.status}:${task.description ?? ""}`)
      .join("|");
    if (syncKey === subtaskSyncKeyRef.current) return;
    subtaskSyncKeyRef.current = syncKey;
    for (const task of tasksToUpdate) {
      updateSubtask(task);
    }
  }, [groupedMessages, updateSubtask]);

  const renderTokenUsage = useCallback(
    ({
      messages,
      turnUsageMessages,
      inlineDebug = true,
      debugMessageIds,
      groupId,
    }: {
      messages: Message[];
      turnUsageMessages?: Message[] | null;
      inlineDebug?: boolean;
      debugMessageIds?: string[];
      groupId?: string;
    }) => {
      const aiMessage = messages.find((m) => m.type === "ai");
      let aiTimestamp = formatMessageTime(
        aiMessage ? getMessageTimestamp(aiMessage) : null,
      );

      // Fallback: use frontend render time if no backend timestamp
      if (!aiTimestamp && groupId) {
        aiTimestamp = timestampMap.get(groupId)!;
      }

      if (tokenUsageInlineMode === "per_turn") {
        // Per-message timestamps are rendered in MessageListItem. Only pass a
        // turn-level timestamp here when the assistant message has none, so we
        // don't render the same timestamp twice.
        const hasBackendTimestamp =
          !!aiMessage && !!getMessageTimestamp(aiMessage);
        return (
          <MessageTokenUsageList
            enabled={true}
            isLoading={thread.isLoading}
            messages={turnUsageMessages ?? []}
            timestamp={hasBackendTimestamp ? undefined : aiTimestamp}
          />
        );
      }

      if (tokenUsageInlineMode === "step_debug" && inlineDebug) {
        const messageIds = new Set(
          debugMessageIds ??
            messages
              .filter((message) => message.type === "ai")
              .map((message) => message.id)
              .filter((id): id is string => typeof id === "string"),
        );
        return (
          <>
            <MessageTokenUsageDebugList
              enabled={true}
              isLoading={thread.isLoading}
              steps={tokenDebugSteps.filter((step) =>
                messageIds.has(step.messageId),
              )}
            />
            {aiTimestamp && (
              <div className="mt-1 text-right text-[10px] text-slate-400">
                {aiTimestamp}
              </div>
            )}
          </>
        );
      }

      // Per-message timestamps are rendered in MessageListItem. Only show a
      // turn-level fallback for assistant turns that lack a backend timestamp.
      if (!aiMessage || getMessageTimestamp(aiMessage)) {
        return null;
      }

      const fallbackTimestamp =
        aiTimestamp ?? (groupId ? timestampMap.get(groupId) : undefined);
      if (!fallbackTimestamp) {
        return null;
      }

      return (
        <div className="mt-1 text-right text-[10px] text-slate-400">
          {fallbackTimestamp}
        </div>
      );
    },
    [thread.isLoading, timestampMap, tokenDebugSteps, tokenUsageInlineMode],
  );

  if (thread.isThreadLoading && messages.length === 0) {
    return <MessageListSkeleton />;
  }

  return (
    <Conversation
      className={cn("flex size-full flex-col", className)}
    >
      <ConversationContent className="mx-auto flex min-h-full w-full max-w-[58rem] flex-col justify-end gap-7 px-4 pt-8 sm:px-6 lg:px-8">
        <LoadMoreHistoryIndicator
          isLoading={isHistoryLoading}
          hasMore={hasMoreHistory}
          loadMore={loadMoreHistory}
        />
        {groupedMessages.map((group, groupIndex) => {
          const turnUsageMessages = turnUsageMessagesByGroupIndex[groupIndex];
          const groupKey = getMessageGroupRenderKey(group, groupIndex);
          const isLastGroup = groupIndex === groupedMessages.length - 1;

          if (group.type === "human" || group.type === "assistant") {
            return (
              <div
                key={groupKey}
                className={cn(
                  "w-full",
                  group.type === "assistant" &&
                    "group/assistant-turn before:bg-foreground/14 relative max-w-[52rem] pl-4 before:absolute before:top-1 before:bottom-1 before:left-0 before:w-0.5 before:rounded-full sm:pl-5",
                )}
              >
                {group.messages.map((msg, messageIndex) => {
                  // 预计算：如果有[工具调用已省略]标记，从当前消息中提取工具名
                  // 注意：只传入当前消息，不要传入整个线程的messages，
                  // 否则会导致其他消息的工具调用被错误地应用到当前消息上
                  let precomputedToolNames: string[][] | undefined = undefined;
                  if (isAiMessage(msg)) {
                    // 按消息对象缓存：历史消息引用不变，不必每次重扫全文
                    const cached = toolNamesCacheRef.current.get(msg);
                    if (cached !== undefined) {
                      precomputedToolNames = cached ?? undefined;
                    } else {
                      const rawContent = extractContentFromMessage(msg);
                      if (rawContent?.includes("[工具调用")) {
                        const { toolNames } = detectToolOmissions(rawContent, [msg]);
                        if (toolNames.length > 0) {
                          precomputedToolNames = toolNames;
                        }
                      }
                      toolNamesCacheRef.current.set(msg, precomputedToolNames ?? null);
                    }
                  }
                  return (
                    <MessageListItem
                      key={getMessageRenderKey(
                        group,
                        groupIndex,
                        msg,
                        messageIndex,
                      )}
                      message={msg}
                      isLoading={thread.isLoading}
                      isStreaming={
                        thread.isLoading &&
                        isLastGroup &&
                        group.type === "assistant"
                      }
                      threadId={threadId}
                      showCopyButton={group.type !== "assistant"}
                      precomputedToolNames={precomputedToolNames}
                      // Always show per-message timestamps on both human and
                      // AI bubbles.  Previously suppressed for assistant
                      // bubbles when tokenUsageInlineMode === "per_turn", but
                      // that relied on the TokenUsage banner to show the time —
                      // and users expect the time directly under each message.
                      showTimestamp
                    />
                  );
                })}
                {group.type === "assistant" &&
                  isLastGroup &&
                  thread.isLoading && (
                    <StreamingIndicator className="mb-1 mt-1" />
                  )}
                {group.type === "assistant" && (
                  <div className="flex min-h-7 w-full items-center gap-2">
                    {renderTokenUsage({
                      messages: group.messages,
                      turnUsageMessages,
                      groupId: group.id,
                    })}
                    {renderAssistantCopyButton(
                      group.messages,
                      thread.isLoading && isLastGroup,
                    )}
                  </div>
                )}
              </div>
            );
          } else if (group.type === "error") {
            // A failed run that produced no assistant output gets one
            // synthetic error turn.  Render it as a standalone alert bubble,
            // not as an assistant reply.
            return (
              <div key={groupKey} className="w-full max-w-[52rem]">
                {group.messages.map((msg, messageIndex) => (
                  <MessageListItem
                    key={getMessageRenderKey(
                      group,
                      groupIndex,
                      msg,
                      messageIndex,
                    )}
                    message={msg}
                    threadId={threadId}
                    showCopyButton={false}
                    showTimestamp={false}
                  />
                ))}
              </div>
            );
          } else if (group.type === "assistant:clarification") {
            const message = group.messages[0];
            if (message && hasContent(message)) {
              const parsedChoices = group.id
                ? parsedChoicesByGroupId.get(group.id)
                : undefined;
              const rawContent = parsedChoices?.prompt ?? extractContentFromMessage(message);
              const { count, toolNames, cleaned } = detectToolOmissions(rawContent, [message]);
              return (
                <div key={groupKey} className="w-full">
                  <MarkdownContent
                    content={cleaned}
                    isLoading={
                      thread.isLoading && isLastGroup
                    }
                    rehypePlugins={rehypePlugins}
                  />
                  {parsedChoices && (
                    <MessageChoiceOptions
                      options={parsedChoices.options}
                      disabled={group.id !== activeChoiceGroupId}
                      onSelect={onChoiceSelect}
                    />
                  )}
                  {renderTokenUsage({
                    messages: group.messages,
                    turnUsageMessages,
                  })}
                </div>
              );
            }
            return null;
          } else if (group.type === "assistant:present-files") {
            const files: string[] = [];
            for (const message of group.messages) {
              if (hasPresentFiles(message)) {
                const presentFiles = extractPresentFilesFromMessage(message);
                files.push(...presentFiles);
              }
            }
            return (
              <div className="w-full" key={groupKey}>
                {group.messages[0] && (hasContent(group.messages[0]) || hasToolCalls(group.messages[0])) && (() => {
                  const rawContent = extractContentFromMessage(group.messages[0]);
                  const { count, toolNames, cleaned } = detectToolOmissions(rawContent, group.messages[0] ? [group.messages[0]] : []);
                  return (
                    <>
                      <MarkdownContent
                        content={cleaned}
                        isLoading={
                          thread.isLoading && isLastGroup
                        }
                        rehypePlugins={rehypePlugins}
                        className="mb-4"
                      />
                    </>
                  );
                })()}
                <ArtifactFileList files={files} threadId={threadId} />
                {renderTokenUsage({
                  messages: group.messages,
                  turnUsageMessages,
                  groupId: group.id,
                })}
              </div>
            );
          } else if (group.type === "assistant:subagent") {
            const tasks = new Set<Subtask>();
            for (const message of group.messages) {
              if (isAiMessage(message)) {
                for (const toolCall of getToolCalls(message)) {
                  if (toolCall.name === "task") {
                    const args = toolCall.args as { subagent_type: string; description: string; prompt: string };
                    const task: Subtask = {
                      id: toolCall.id!,
                      subagent_type: args.subagent_type,
                      description: args.description,
                      prompt: args.prompt,
                      status: "in_progress",
                    };
                    tasks.add(task);
                  }
                }
              } else if (message.type === "tool") {
                const taskId = message.tool_call_id;
                if (taskId) {
                  const parsed = parseSubtaskResult(
                    extractTextFromMessage(message),
                  );
                  tasks.add({ id: taskId, ...parsed } as Subtask);
                }
              }
            }

            const results: React.ReactNode[] = [];
            const subagentDebugMessageIds: string[] = [];
            if (tasks.size > 0) {
              results.push(
                <div
                  key="subtask-count"
                  className="text-muted-foreground pt-2 text-sm font-normal"
                >
                  {t.subtasks.executing(tasks.size)}
                </div>,
              );
            }
            for (const message of group.messages.filter(
              (message) => message.type === "ai",
            )) {
              if (hasReasoning(message)) {
                results.push(
                  <MessageGroup
                    key={"thinking-group-" + message.id}
                    messages={[message]}
                    isLoading={thread.isLoading}
                    tokenDebugSteps={tokenDebugSteps.filter(
                      (step) => step.messageId === message.id,
                    )}
                    showTokenDebugSummaries={
                      tokenUsageInlineMode === "step_debug"
                    }
                  />,
                );
              } else if (message.id) {
                subagentDebugMessageIds.push(message.id);
              }
              const taskIds = getToolCalls(message)
                .filter((toolCall) => toolCall.name === "task")
                .map((toolCall) => toolCall.id);
              for (const taskId of taskIds ?? []) {
                results.push(
                  <SubtaskCard
                    key={"task-group-" + taskId}
                    taskId={taskId!}
                    isLoading={thread.isLoading}
                  />,
                );
              }
            }
            return (
              <div
                key={`subtask-group-${groupKey}`}
                className="relative z-1 flex flex-col gap-2"
              >
                {results}
                {renderTokenUsage({
                  messages: group.messages,
                  turnUsageMessages,
                  debugMessageIds: subagentDebugMessageIds,
                  groupId: group.id,
                })}
              </div>
            );
          }
          // 处理 assistant:processing / 其他组 - 显示工具调用横幅 + ChainOfThought
          const processingContent = (() => {
            // 合并所有 AI 消息的内容
            const contents: string[] = [];
            for (const m of group.messages) {
              if (isAiMessage(m)) {
                const c = extractContentFromMessage(m);
                if (c) contents.push(c);
              }
            }
            const combinedRawContent = contents.join("\n\n");
            const { count, toolNames, cleaned } = detectToolOmissions(combinedRawContent, group.messages);
            // Processing groups render concrete tool cards via <MessageGroup/> —
            // the omission banner would be a redundant repeat of the same info,
            // so suppress it when any AI message in the group has tool_calls.
            const hasAnyConcreteToolCalls = group.messages.some(
              (m) => isAiMessage(m) && getToolCalls(m).length > 0,
            );
            const visibleCount = hasAnyConcreteToolCalls ? 0 : count;
            const cleanedEmpty = cleaned.trim().length === 0;
            return {
              count: visibleCount,
              toolNames,
              cleaned,
              hasAnyContent: combinedRawContent.trim().length > 0,
              // 内容全是 [工具调用: xxx] 占位标记、且没有真实工具卡片可展示：
              // strip 之后是空气泡，改为一句可理解的状态提示，避免"空白回复"。
              showEmptyHint:
                combinedRawContent.trim().length > 0 &&
                cleanedEmpty &&
                !hasAnyConcreteToolCalls,
            };
          })();
          return (
            <div key={`group-${groupKey}`} className="w-full max-w-[52rem]">
              <MessageGroup
                messages={group.messages}
                isLoading={thread.isLoading}
                tokenDebugSteps={tokenDebugSteps.filter((step) =>
                  group.messages.some(
                    (message) => message.id === step.messageId,
                  ),
                )}
                showTokenDebugSummaries={tokenUsageInlineMode === "step_debug"}
              />
              {processingContent.hasAnyContent && processingContent.cleaned.trim().length > 0 && (
                <MarkdownContent
                  content={processingContent.cleaned}
                  isLoading={thread.isLoading}
                  rehypePlugins={rehypePlugins}
                  className="mb-4"
                />
              )}
              {processingContent.showEmptyHint &&
                !(thread.isLoading && isLastGroup) && (
                  <div className="mb-4 rounded-md border border-border/60 bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
                    {t.toolCalls.emptyReplyHint}
                  </div>
                )}
              {isLastGroup && thread.isLoading && (
                <StreamingIndicator className="mb-1 mt-1" />
              )}
              {renderTokenUsage({
                messages: group.messages,
                turnUsageMessages,
                inlineDebug: false,
                groupId: group.id,
              })}
            </div>
          );
        })}
        {thread.isLoading &&
          (!lastGroup || lastGroup.type === "human") && (
          <StreamingIndicator className="my-4" />
        )}
        <div style={{ height: `${paddingBottom}px`}} />
      </ConversationContent>
    </Conversation>
  );
}

/**
 * 页面级重渲染（每个 token 一次）不应连带重渲染整条消息列表：
 * `thread` 由 useThreadStream 以节流快照的形式返回，引用稳定时直接跳过。
 * 默认 props 比较即可 —— 所有回调都由父级 useCallback 保持稳定。
 */
export const MessageList = memo(MessageList_);
MessageList.displayName = "MessageList";
