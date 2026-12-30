/**
 * Finds the pages that a project has because an installed package can fill them.
 *
 * Observatory has one page for each such capability, whichever package provides it. The API says
 * which ones there are, who fills each, and what can be done there.
 */
import * as React from 'react'
import { notFound } from '@tanstack/react-router'
import type { Known } from '@/lib/data/api/core'

export type CapabilityPage = Known['environments']['capability_pages'][number]
export type CapabilityPageName = CapabilityPage['page']

export const CapabilityPages = React.createContext<Array<CapabilityPage>>([])

/** The page for a capability, or nothing where no package provides it. */
export const useCapabilityPage = (name: CapabilityPageName) =>
  React.useContext(CapabilityPages).find(({ page }) => page === name)

/** What can be done on a page. It has no button for the rest. */
export function useCan(name: CapabilityPageName) {
  const page = useCapabilityPage(name)
  return (action: string) => Boolean(page?.actions.includes(action))
}

/** For the loader of such a page: without the capability, its address leads nowhere. */
export function requirePage(
  name: CapabilityPageName,
  {
    away,
    capabilityPages,
  }: { away: boolean; capabilityPages: Array<CapabilityPage> },
) {
  // While nothing answers nobody knows, and the shell says so.
  if (!away && !capabilityPages.some(({ page }) => page === name))
    throw notFound()
}
