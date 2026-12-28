/** What a notification says in a line or two, and the page that it leads to. */
import { linkOptions } from '@tanstack/react-router'
import { eventName } from '@/components/incidents/events'
import { reasonStory } from '@/components/activity/reason'
import type { AlertItem, NotificationItem } from '@/lib/data/api/notifications'
import type { Env } from '@/lib/data/types'
import type { NameOfJob } from '@/components/pipelines/job-name'

function alertLink(item: AlertItem, env: Env) {
  const search = { env }
  switch (item.kind) {
    case 'service_unhealthy':
      return {
        says: 'Open Services',
        link: linkOptions({ to: '/services', search }),
      }
    case 'computer_low':
      return {
        says: 'Open System health',
        link: linkOptions({ to: '/system-health', search }),
      }
    case 'backup_failed':
      return {
        says: 'Open Backups',
        link: linkOptions({ to: '/backups', search }),
      }
    case 'approval_waiting':
      // Home lists what waits for a decision.
      return { says: 'Open Home', link: linkOptions({ to: '/', search }) }
  }
  if (item.run_id)
    return {
      says: 'Open the run',
      link: linkOptions({
        to: '/runs/$runId',
        params: { runId: item.run_id },
        search,
      }),
    }
  if (item.asset_id)
    return {
      says: 'Open the table',
      link: linkOptions({
        to: '/assets/$assetId',
        params: { assetId: item.asset_id },
        search,
      }),
    }
  return null
}

/** Where to look next, or null when there is no page for it. */
export function noticeLink(item: NotificationItem, env: Env) {
  switch (item.type) {
    case 'failed_load':
      return {
        says: 'See what to check',
        link: linkOptions({
          to: '/runs/causes/$causeId',
          params: { causeId: item.reason.id },
          search: { env, range: '7d' },
        }),
      }
    case 'incident':
      return {
        says: 'Open incident',
        link: linkOptions({
          to: '/incidents/$incidentId',
          params: { incidentId: item.incident_id },
          search: { env },
        }),
      }
    case 'alert':
      return alertLink(item, env)
  }
}

export function noticeWords(item: NotificationItem, nameOf?: NameOfJob) {
  switch (item.type) {
    case 'failed_load':
      return {
        title: `Loads fail: ${item.reason.title}`,
        body: reasonStory(item.reason, { nameOf }),
      }
    case 'incident':
      return { title: eventName(item.kind), body: item.title }
    case 'alert':
      return { title: item.title, body: item.message }
  }
}
