/** A project whose tables have branches, for tests of what leads to one. */
import { CapabilityPages } from './capability-pages'
import type * as React from 'react'
import type { CapabilityPage } from './capability-pages'

export const branchesPage: CapabilityPage = {
  page: 'branches',
  provider: 'Orchard',
  actions: ['create', 'delete', 'merge'],
}

export const WithBranches = ({ children }: { children: React.ReactNode }) => (
  <CapabilityPages value={[branchesPage]}>{children}</CapabilityPages>
)
