"use client";

import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useSyncExternalStore,
  type ReactNode,
} from "react";

/**
 * A slot that lets a page inside the settings <DialogContent> hand its
 * secondary (nested) dialog to the settings <Dialog> root, so the nested
 * modal is rendered as a sibling instead of a descendant of <DialogContent>.
 *
 * Radix tracks modal layers on `document.body` (pointer-events / scroll lock).
 * Keeping secondary modals nested inside the settings content stacks two
 * modal layers and makes interleaved close/unmount orders able to leak the
 * body lock. Rendering them as siblings removes that nesting.
 */
export type SettingsDialogSlotKey = "model";

type SlotState = Record<SettingsDialogSlotKey, ReactNode>;

export type SettingsDialogSlotStore = {
  getSnapshot: () => SlotState;
  subscribe: (listener: () => void) => () => void;
  set: (key: SettingsDialogSlotKey, node: ReactNode) => void;
};

export function createSettingsDialogSlotStore(): SettingsDialogSlotStore {
  let state: SlotState = { model: null };
  const listeners = new Set<() => void>();
  return {
    getSnapshot: () => state,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    set: (key, node) => {
      if (state[key] === node) return;
      state = { ...state, [key]: node };
      listeners.forEach((listener) => listener());
    },
  };
}

const SlotStoreContext = createContext<SettingsDialogSlotStore | null>(null);

export function SettingsDialogSlotProvider({
  store,
  children,
}: {
  store: SettingsDialogSlotStore;
  children: ReactNode;
}) {
  return (
    <SlotStoreContext.Provider value={store}>
      {children}
    </SlotStoreContext.Provider>
  );
}

/** Rendered next to <Dialog>; hosts the dialog a page registered for a slot. */
export function SettingsDialogSlotHost({
  slot,
}: {
  slot: SettingsDialogSlotKey;
}) {
  const store = useContext(SlotStoreContext);
  if (!store) return null;
  return <SlotContent store={store} slot={slot} />;
}

function SlotContent({
  store,
  slot,
}: {
  store: SettingsDialogSlotStore;
  slot: SettingsDialogSlotKey;
}) {
  const state = useSyncExternalStore(
    store.subscribe,
    store.getSnapshot,
    store.getSnapshot,
  );
  return <>{state[slot]}</>;
}

// useLayoutEffect warns during SSR; fall back to useEffect on the server.
const useIsomorphicLayoutEffect =
  typeof window !== "undefined" ? useLayoutEffect : useEffect;

/**
 * Registers `node` for the given slot. Returns whether a host is available;
 * callers should render `node` inline as a fallback when it is not.
 */
export function useSettingsDialogSlot(
  slot: SettingsDialogSlotKey,
  node: ReactNode,
): boolean {
  const store = useContext(SlotStoreContext);

  useIsomorphicLayoutEffect(() => {
    store?.set(slot, node);
  });

  useEffect(() => {
    return () => store?.set(slot, null);
  }, [store, slot]);

  return store != null;
}

/**
 * Convenience wrapper: hands its children (the secondary dialog) to the
 * settings host and renders nothing inline when a host is present.
 */
export function SettingsDialogSlot({
  slot,
  children,
}: {
  slot: SettingsDialogSlotKey;
  children: ReactNode;
}) {
  const hosted = useSettingsDialogSlot(slot, children);
  return hosted ? null : <>{children}</>;
}

