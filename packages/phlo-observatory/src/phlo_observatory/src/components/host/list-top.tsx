/** Above a list about the lakehouse's computer: what it is doing now, and whether the list is old. */
import { GoingOn } from '@/components/host/going-on'
import { SeenBefore } from '@/components/host/not-seen'
import { useTimeZone } from '@/lib/time'
import type * as React from 'react'
import type { HostJobs } from '@/lib/data/api/host'

export function ListTop({
  look,
  host,
  busy,
}: {
  look: React.ComponentProps<typeof SeenBefore>['look']
  host: HostJobs | null
  /** This page asked for something itself, and shows how it goes. */
  busy: boolean
}) {
  const zone = useTimeZone()
  return (
    <>
      {busy ? null : <GoingOn jobs={host?.items} strip />}
      <SeenBefore look={look} zone={zone} />
    </>
  )
}
