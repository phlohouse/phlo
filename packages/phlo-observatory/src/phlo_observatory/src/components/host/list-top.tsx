/** Above a list about the lakehouse's computer: whether the list is old. */
import { SeenBefore } from '@/components/host/not-seen'
import { Said } from '@/components/ui/notice'
import { useTimeZone } from '@/lib/time'
import type * as React from 'react'
import type { HostJobs } from '@/lib/data/api/host'

/** Something was changed after the computer looked, so what it saw is not true any more. */
const isOutdated = (seenAt: string | null, jobs: HostJobs['items']) =>
  seenAt !== null &&
  jobs.some(
    ({ finished_at: at }) => at !== null && Date.parse(at) > Date.parse(seenAt),
  )

export function ListTop({
  look,
  host,
}: {
  look: React.ComponentProps<typeof SeenBefore>['look']
  host: HostJobs | null
}) {
  const zone = useTimeZone()
  return (
    <>
      <SeenBefore look={look} zone={zone} />
      {look.looking && isOutdated(look.seen_at, host?.items ?? []) ? (
        <Said className="shrink-0 border-b border-line px-4 py-1.5 @two/page:px-5">
          Looking again after the last change. Until then, this is how it was
          before.
        </Said>
      ) : null}
    </>
  )
}
