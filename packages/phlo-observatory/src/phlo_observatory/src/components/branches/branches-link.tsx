/** Leads to a branch, in a project whose tables have branches. */
import { Link } from '@tanstack/react-router'
import { useCapabilityPage } from '@/lib/capability-pages'
import type * as React from 'react'

export function BranchesLink({
  search,
  className,
  children,
  otherwise = null,
}: {
  search: { env: string; branch?: string; dialog?: 'new-branch' }
  className?: string
  children: React.ReactNode
  /** What stands there in a project without branches. */
  otherwise?: React.ReactNode
}) {
  if (!useCapabilityPage('branches')) return otherwise
  return (
    <Link to="/branches" search={search} className={className}>
      {children}
    </Link>
  )
}
