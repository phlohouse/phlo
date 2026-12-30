/** A project with a query engine, notebooks, reports and models, for tests of what leads there. */
import { CapabilityPages } from './capability-pages'
import type * as React from 'react'
import type { CapabilityPage } from './capability-pages'

const installed: Array<CapabilityPage> = [
  { page: 'query', provider: 'Abacus', actions: [] },
  { page: 'notebooks', provider: null, actions: [] },
  { page: 'reports', provider: null, actions: [] },
  { page: 'models', provider: 'Loom', actions: ['create'] },
  { page: 'changes', provider: 'Loom', actions: [] },
]

export const WithInstalled = ({ children }: { children: React.ReactNode }) => (
  <CapabilityPages value={installed}>{children}</CapabilityPages>
)
