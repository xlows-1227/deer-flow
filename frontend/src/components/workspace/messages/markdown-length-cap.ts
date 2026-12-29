/**
 * 单条消息内容长度上限。LLM 退化时可能生成数万字的重复文本，
 * 完整渲染会导致主线程阻塞。超过此长度时截断并提示用户。
 *
 * 上限在流式阶段同样生效：模型退化时流式输出正是最需要止损的场景，
 * 而流式分支只需要切片，不需要正则预处理。
 */
export const MAX_RENDERABLE_CONTENT_LENGTH = 20000;

/**
 * Truncate *text* to {@link MAX_RENDERABLE_CONTENT_LENGTH} characters and
 * append a notice. Text within the limit is returned unchanged.
 */
export function applyRenderableLengthCap(text: string): string {
  if (text.length <= MAX_RENDERABLE_CONTENT_LENGTH) return text;
  const truncated = text.slice(0, MAX_RENDERABLE_CONTENT_LENGTH);
  return `${truncated}\n\n> ⚠️ 内容过长（${text.length} 字符），已截断显示。`;
}
