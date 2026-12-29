/** Reads what a part of a page needs, once someone gets to that part. */
import * as React from 'react'
import { QueryClient, useQuery } from '@tanstack/react-query'
import { useRouterState } from '@tanstack/react-router'
import { errorWords } from './words'

// Shared, so that stepping back to something shows it at once.
const kept = new QueryClient({
  defaultOptions: { queries: { retry: false, staleTime: 10_000 } },
})

/** Read everything again. A test starts with it. */
export const forgetReads = () => kept.clear()

/** Read this again, on every page that shows it. */
export const readAgain = (...key: ReadonlyArray<unknown>) =>
  kept.invalidateQueries({ queryKey: key })

export type Read<T> = {
  value: T | null
  error: string | null
  /** There is no answer yet. */
  pending: boolean
  /** The last look got no answer. What an earlier one brought is still there. */
  failing: boolean
}

/** The answer for a key, read again whenever the page around it is. */
export function useRead<T>(
  key: ReadonlyArray<unknown>,
  read: () => Promise<T>,
  enabled = true,
  /**
   * How often to read it again by itself, in ms, and whether also in a tab nobody looks at.
   * It can go by the last answer: what is over is not read again.
   * What lies around the pages need not be read with each of them.
   */
  {
    every,
    hidden = false,
    withPage = true,
  }: {
    every?: number | ((value: T | undefined) => number | undefined)
    hidden?: boolean
    withPage?: boolean
  } = {},
): Read<T> {
  const answer = useQuery(
    {
      queryKey: key,
      queryFn: read,
      enabled,
      refetchInterval:
        typeof every === 'function'
          ? ({ state }) => every(state.data) ?? false
          : (every ?? false),
      refetchIntervalInBackground: hidden,
    },
    kept,
  )
  const page = useRouterState({
    select: (state) => state.matches.at(-1)?.updatedAt,
  })
  const shown = React.useRef(page)
  const { refetch, isFetching } = answer
  React.useEffect(() => {
    if (shown.current === page) return
    shown.current = page
    if (withPage && enabled && !isFetching) void refetch()
  }, [page, withPage, enabled, isFetching, refetch])
  return {
    value: answer.data ?? null,
    error:
      answer.error && answer.data === undefined
        ? errorWords(answer.error)
        : null,
    pending: enabled && answer.isPending,
    failing: answer.isError,
  }
}
