export type InputMode = "flash" | "thinking" | "pro" | "ultra";

/**
 * Pick a default mode when the user has not chosen one yet.
 *
 * An explicit selection is always preserved: model capabilities only decide
 * whether thinking parameters are sent, not whether a mode can be selected.
 */
export function getResolvedMode(
  mode: InputMode | undefined,
  supportsThinking: boolean,
): InputMode {
  return mode ?? (supportsThinking ? "thinking" : "flash");
}

/**
 * True when the selected mode expects thinking but the model will not receive
 * thinking parameters. The UI still allows the selection and only shows a hint.
 */
export function isModeDegraded(
  mode: InputMode | undefined,
  sendsThinkingParams: boolean,
): boolean {
  return (
    (mode === "thinking" || mode === "pro" || mode === "ultra") &&
    !sendsThinkingParams
  );
}
