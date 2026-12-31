/** Counts what needs attention and what is running, for the numbers beside areas and pages in the menu. */
import { environmentServices, serviceHealthTone } from '@/lib/data/api/client'
import { isStanding } from '@/lib/reasons'
import { runningShort } from '@/lib/system-health'
import { troubled, updateWords } from '@/lib/upkeep'
import { counted, listed, number } from '@/lib/words'
import type { MenuBadge, MenuBadges } from '@/lib/navigation'
import type { NavAreaId } from './nav-items'
import type { Activity } from '@/lib/data/api/activity'
import type { ObservatoryServiceList } from '@/lib/data/api/client'
import type { HostHealth } from '@/lib/data/api/host'
import type { Upkeep } from '@/lib/data/api/upkeep'

/** The reasons that still stop tables from loading, or jobs from working. */
export const standingReasons = (activity: Activity) =>
  activity.reasons.filter(isStanding)

export const servicesDown = (services: ObservatoryServiceList['items']) =>
  environmentServices(services).filter(
    (service) => serviceHealthTone(service) === 'bad',
  )

export function navBadges(
  activity: Activity | null,
  services: ObservatoryServiceList['items'] | null,
  health: HostHealth | null,
  /** How many things that agents asked for wait for a person. */
  asked: number,
  upkeep: Upkeep | null = null,
): MenuBadges<NavAreaId> {
  const failing = activity ? standingReasons(activity).length : 0
  const running = activity?.runs.running ?? 0
  const down = services ? servicesDown(services).length : 0
  const short = health ? runningShort(health) : []
  const failed = upkeep ? troubled(upkeep) : []
  const badges: Record<'home' | 'runs' | 'lakehouse', Array<MenuBadge>> = {
    home: [
      {
        count: asked,
        tone: 'warn',
        says: `${counted(asked, 'agent request')} to decide about`,
        page: '/requests',
      },
    ],
    runs: [
      {
        count: failing,
        tone: 'bad',
        says: counted(failing, 'problem'),
        page: '/runs',
      },
      {
        count: running,
        tone: 'now',
        says: `${number(running)} running`,
        page: '/runs',
      },
    ],
    lakehouse: [
      {
        count: down,
        tone: 'bad',
        says: `${counted(down, 'service')} down`,
        page: '/services',
      },
      {
        count: short.length,
        tone: short.some(({ mark }) => mark === 'bad') ? 'bad' : 'warn',
        says: listed(short.map(({ title }) => title)),
        page: '/system-health',
      },
      {
        count: upkeep?.update ? 1 : 0,
        tone: 'warn',
        says: upkeep?.update ? updateWords(upkeep.update) : '',
        page: '/upgrades',
      },
      {
        count: failed.length,
        tone: 'bad',
        says: `${listed(failed.map(({ title }) => title))}: it did not work`,
        page: '/upkeep',
      },
    ],
  }
  const needed = (all: Array<MenuBadge>) => all.filter(({ count }) => count > 0)
  return {
    home: needed(badges.home),
    runs: needed(badges.runs),
    lakehouse: needed(badges.lakehouse),
  }
}
