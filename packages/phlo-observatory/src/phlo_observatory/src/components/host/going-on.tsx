/** Says what the lakehouse's computer is doing now, to everyone who opens a page about it. */
import { Notice } from '@/components/ui/notice'
import { isOver } from '@/lib/data/api/host'
import type { HostJob } from '@/lib/data/api/host'

function how({ state, left_alone: alone }: HostJob) {
  if (state === 'waiting')
    return alone ? 'waits until phlo’s helper runs again' : 'waiting now'
  return alone ? 'broken off, because phlo’s helper stopped' : 'going on now'
}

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
    <Notice strip={strip} tone={job.left_alone ? 'warn' : 'info'}>
      {job.title}: {how(job)}
      {Array.isArray(services) ? ` (${services.join(', ')})` : ''}.{' '}
      {job.asked_by} asked for it.
    </Notice>
  )
}
