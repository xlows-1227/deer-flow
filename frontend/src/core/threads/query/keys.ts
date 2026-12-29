/**
 * Query keys of the thread queries.
 *
 * They live in their own module so that a caller can invalidate a query
 * without importing the barrel that also carries the query hooks: mocking the
 * barrel (in tests) must not silently drop the key and turn the invalidation
 * into a no-op.
 */

/**
 * Query key of a thread's run list.
 *
 * The run list is what drives the message history: the history loader
 * re-composes the messages whenever the runs snapshot changes.  Invalidating
 * this key is therefore how a caller asks for "reload the history of this
 * thread" — use it instead of an ad-hoc key, which silently does nothing.
 */
export function threadRunsQueryKey(threadId?: string) {
  return ["thread", threadId] as const;
}
