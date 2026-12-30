/** Runs that write to a private copy first, and the ones that wait for someone to approve them. */
import { createFileRoute } from '@tanstack/react-router'
import { PageHeader } from '@/components/phlo/page'
import { requirePage } from '@/lib/capability-pages'
import { WapRuns } from '@/components/activity/checked-first'

export const Route = createFileRoute('/_app/checked-first')({
  loader: ({ context }) => requirePage('checked_first', context),
  head: () => ({ meta: [{ title: 'Checked first · phlo' }] }),
  component: CheckedFirstPage,
})

function CheckedFirstPage() {
  const { env } = Route.useSearch()
  return (
    <>
      <PageHeader title="Checked first" />
      <WapRuns key={env} env={env} />
    </>
  )
}
