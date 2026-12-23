/** Says what the lakehouse's computer is doing now, to everyone who opens a page about it. */
import { Notice } from '@/components/ui/notice'
import { isOver } from '@/lib/data/api/host'
import type { HostJob } from '@/lib/data/api/host'

export function GoingOn({
  jobs = [],
  strip,
}: {
  jobs?: Array<HostJob>
  /** Across the top of a list, without a frame. */
  strip?: boolean
}) {
  const job = jobs.find((one) => !isOver(one))
  if (!job) return null
  const { services } = job.details
  return (
    <Notice strip={strip}>
      {job.title}: {job.state === 'waiting' ? 'waiting' : 'going on'} now
      {Array.isArray(services) ? ` (${services.join(', ')})` : ''}.{' '}
      {job.asked_by} asked for it.
    </Notice>
  )
}
