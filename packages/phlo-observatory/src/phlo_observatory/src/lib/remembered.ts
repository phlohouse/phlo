/** Keeps small choices in this browser, such as your domains and what you had open. */
import * as React from 'react'

const changed = 'phlo:remembered'

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key)
  } catch {
    // Storage can be switched off. The page works without it.
    return null
  }
}

function subscribe(notify: () => void) {
  window.addEventListener(changed, notify)
  window.addEventListener('storage', notify)
  return () => {
    window.removeEventListener(changed, notify)
    window.removeEventListener('storage', notify)
  }
}

export function remember(key: string, value: unknown) {
  try {
    window.localStorage.setItem(key, JSON.stringify(value))
    window.dispatchEvent(new Event(changed))
  } catch {
    // Full or switched off: nothing to do.
  }
}

/** A remembered value. `parse` turns whatever is stored into one, or a default. */
export function useRemembered<T>(key: string, parse: (stored: unknown) => T) {
  const text = React.useSyncExternalStore(
    subscribe,
    () => read(key),
    () => null,
  )
  const parser = React.useRef(parse)
  parser.current = parse
  return React.useMemo(() => {
    try {
      return parser.current(text === null ? undefined : JSON.parse(text))
    } catch {
      return parser.current(undefined)
    }
  }, [text])
}
