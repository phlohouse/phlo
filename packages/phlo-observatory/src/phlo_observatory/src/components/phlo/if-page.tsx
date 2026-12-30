/** Shows what leads to a page, or needs one, in a project that has that page. */
import { useCapabilityPage } from '@/lib/capability-pages'
import type * as React from 'react'
import type { CapabilityPageName } from '@/lib/capability-pages'

export function IfPage({
  name,
  otherwise = null,
  children,
}: {
  name: CapabilityPageName
  /** What stands there in a project without the page. */
  otherwise?: React.ReactNode
  children: React.ReactNode
}) {
  return useCapabilityPage(name) ? children : otherwise
}
