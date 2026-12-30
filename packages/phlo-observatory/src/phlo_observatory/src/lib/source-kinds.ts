/** Which ways to load data the installed packages bring, and which pages that gives a project. */
import { notFound } from '@tanstack/react-router'
import { optionalRead } from '@/lib/data/api/client'
import { getSourceKinds } from '@/lib/data/api/sources'
import type { SourceKind } from '@/lib/data/api/sources'

export const readSourceKinds = () => optionalRead(getSourceKinds())
export type SourceKinds = Awaited<ReturnType<typeof readSourceKinds>>

/** Whether an installed package loads data this way. */
export const offers = (kinds: SourceKinds, flow: SourceKind['flow']) =>
  kinds.state === 'available' &&
  kinds.data.items.some((kind) => kind.flow === flow)

/** Whether it is known that no package does. While nothing answers, nobody knows. */
export const lacks = (kinds: SourceKinds, flow: SourceKind['flow']) =>
  kinds.state === 'available' && !offers(kinds, flow)

/** For the loader of a page that loads data this way: without a package, it leads nowhere. */
export async function requireKind(flow: SourceKind['flow']) {
  if (lacks(await readSourceKinds(), flow)) throw notFound()
}
