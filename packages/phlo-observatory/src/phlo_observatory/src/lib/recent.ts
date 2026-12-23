/** Remembers the last few things someone opened, for "Where you left off". */
import * as React from 'react'
import { useRouterState } from '@tanstack/react-router'
import { z } from 'zod'
import { remember, useRemembered } from './remembered'
import { tableName } from './words'

const recentSchema = z.array(
  z.object({
    kind: z.enum(['table', 'notebook', 'job']),
    id: z.string(),
    label: z.string(),
  }),
)
export type Recent = z.infer<typeof recentSchema>[number]

const kept = 4
const keyFor = (env: string) => `phlo:recent:${env}`
const parse = (stored: unknown) => recentSchema.safeParse(stored).data ?? []

/** What a page is about, for the pages worth going back to. */
export function recentOf(
  pathname: string,
  search: Record<string, unknown>,
): Recent | null {
  const [area, id, more] = pathname.split('/').filter(Boolean)
  if (area === 'assets' && id) {
    const asset = decodeURIComponent(id)
    return { kind: 'table', id: asset, label: tableName(asset) }
  }
  if (area === 'pipelines' && id && !more && id !== 'timeline') {
    const job = decodeURIComponent(id)
    return job.startsWith('__') ? null : { kind: 'job', id: job, label: job }
  }
  if (area === 'notebooks' && typeof search.path === 'string')
    return {
      kind: 'notebook',
      id: search.path,
      label: tableName(search.path).replace(/\.ipynb$/, ''),
    }
  return null
}

const readRecent = (env: string) =>
  parse(JSON.parse(window.localStorage.getItem(keyFor(env)) ?? '[]'))

/** The table is gone, so there is no way back to it. */
export const forgetRecent = (env: string, table: string) =>
  remember(
    keyFor(env),
    readRecent(env).filter(
      (item) => item.kind !== 'table' || item.id !== table,
    ),
  )

export function useRecent(env: string) {
  const items = useRemembered(keyFor(env), parse)
  const location = useRouterState({ select: (state) => state.location })
  React.useEffect(() => {
    const opened = recentOf(location.pathname, location.search)
    if (!opened) return
    const before = readRecent(env)
    remember(
      keyFor(env),
      [
        opened,
        ...before.filter(
          (item) => item.kind !== opened.kind || item.id !== opened.id,
        ),
      ].slice(0, kept),
    )
  }, [env, location])
  return items
}
