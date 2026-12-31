/** What a notification says in a line or two, and the page that it leads to. */
import { linkOptions } from '@tanstack/react-router'
import { reasonStory } from '@/components/activity/reason'
import { problemPlace } from '@/components/problems/line'
import type {
  AlertItem,
  NotificationItem,
  ProblemItem,
} from '@/lib/data/api/notifications'
import type { Env } from '@/lib/data/types'
import type { NameOfJob } from '@/components/jobs/job-name'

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
    case 'upkeep_failed':
      return {
        says: 'Open Upkeep',
        link: linkOptions({ to: '/upkeep', search }),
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
    case 'problem':
      return {
        says: 'See the problem',
        link: problemPlace(item.problem_id, env),
      }
    case 'alert':
      return alertLink(item, env)
  }
}

const did: Record<string, string> = {
  reported: 'reported a problem',
  handed_over: 'handed a problem over',
  let_go: 'let go of a problem',
  noted: 'wrote a note',
  looked_into: 'had Flo look into a problem',
  looked_into_itself: 'looked into a problem',
  issue: 'made an issue about a problem',
  issue_closed: 'closed the issue about a problem',
  checked: 'ran the check again',
  solved: 'solved a problem',
  reopened: 'opened a problem again',
}

/** What happened to a problem, and who did it. */
export function problemNews({ kind, actor_name: who }: ProblemItem) {
  if (kind === 'over') return 'It works again'
  const what = did[kind] ?? 'changed a problem'
  return `${who ?? 'phlo'} ${what}`
}

export function noticeWords(item: NotificationItem, nameOf?: NameOfJob) {
  switch (item.type) {
    case 'failed_load':
      return {
        title: `Loads fail: ${item.reason.title}`,
        body: reasonStory(item.reason, { nameOf }),
      }
    case 'problem':
      return { title: problemNews(item), body: item.title }
    case 'alert':
      return { title: item.title, body: item.message }
  }
}
