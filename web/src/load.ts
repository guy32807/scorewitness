import { onScopeDispose, ref, shallowRef, watch } from 'vue'
import { ApiError } from './api'

export const messageOf = (e: unknown) => {
  if (e instanceof ApiError) return e.message
  console.error(e)
  return 'Something went wrong on this page.'
}

/** Loads something, again whenever `source` changes. An answer that comes too late is dropped. */
export function useLoaded<S, T>(source: () => S, load: (source: S, signal: AbortSignal) => Promise<T>) {
  const data = shallowRef<T>()
  const error = ref<string>()
  let current: AbortController | undefined

  async function run() {
    current?.abort()
    const mine = (current = new AbortController())
    error.value = undefined
    try {
      const found = await load(source(), mine.signal)
      if (!mine.signal.aborted) data.value = found
    } catch (e) {
      if (mine.signal.aborted) return
      data.value = undefined
      error.value = messageOf(e)
    }
  }

  watch(source, run, { immediate: true })
  onScopeDispose(() => current?.abort())
  return { data, error, again: run }
}
