/** Stands in for a page that only administrators see. */
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState } from '@/components/phlo/states'
import type * as React from 'react'

export function AdminsOnly({
  page,
  title,
  children,
}: {
  page: string
  title: string
  children: React.ReactNode
}) {
  return (
    <>
      <PageHeader title={page} />
      <PageBody>
        <EmptyState title={title}>{children}</EmptyState>
      </PageBody>
    </>
  )
}
