/** Remembers the last few things someone opened, for "Where you left off". */
import * as React from 'react'
import { useRouterState } from '@tanstack/react-router'
import { z } from 'zod'
import { useCapabilityPage } from './capability-pages'
import { remember, useRemembered } from './remembered'
import { formatJobLabel } from './job-label'
import { tableName } from './words'

const recentSchema = z.array(
  z.object({
    kind: z.enum(['table', 'file', 'notebook', 'job']),
    id: z.string(),
    label: z.string(),
  }),
)
export type Recent = z.infer<typeof recentSchema>[number]

const kept = 4
/** Tables and exported files have the same kind of page. */
const pageOf = ({ kind }: Recent) => (kind === 'file' ? 'table' : kind)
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
  if (area === 'jobs' && id && !more && id !== 'timeline') {
    const job = decodeURIComponent(id)
    return job.startsWith('__')
      ? null
      : { kind: 'job', id: job, label: formatJobLabel(job) }
  }
  if (area === 'notebooks' && typeof search.path === 'string')
    return {
      kind: 'notebook',
      id: search.path,
      label: tableName(search.path).replace(/\.ipynb$/, ''),
    }
  return null
}

const exportPageSchema = z.object({
  asset: z.object({ id: z.string(), exported: z.object({}) }),
})
/** The exported file that is open. Its address is like that of a table. */
const exportedFile = (pages: Array<{ loaderData?: unknown }>) =>
  pages
    .map(({ loaderData }) => exportPageSchema.safeParse(loaderData).data)
    .find(Boolean)?.asset.id

const readRecent = (env: string) =>
  parse(JSON.parse(window.localStorage.getItem(keyFor(env)) ?? '[]'))

/** The table is gone, so there is no way back to it. */
export const forgetRecent = (env: string, table: string) =>
  remember(
    keyFor(env),
    readRecent(env).filter(
      (item) => pageOf(item) !== 'table' || item.id !== table,
    ),
  )

export function useRecent(env: string) {
  const items = useRemembered(keyFor(env), parse)
  const location = useRouterState({ select: (state) => state.location })
  const file = useRouterState({
    select: ({ matches }) => exportedFile(matches),
  })
  const missing = useRouterState({
    select: ({ matches }) =>
      matches.some(({ status }) => status === 'notFound'),
  })
  React.useEffect(() => {
    const page = recentOf(location.pathname, location.search)
    if (!page) return
    const opened: Recent = page.id === file ? { ...page, kind: 'file' } : page
    const others = readRecent(env).filter(
      (item) => pageOf(item) !== pageOf(opened) || item.id !== opened.id,
    )
    // There is no way back to what is not there.
    remember(keyFor(env), missing ? others : [opened, ...others].slice(0, kept))
  }, [env, file, location, missing])
  // One of a page that the project no longer has would lead nowhere.
  const notebooks = Boolean(useCapabilityPage('notebooks'))
  return items.filter(({ kind }) => kind !== 'notebook' || notebooks)
}
