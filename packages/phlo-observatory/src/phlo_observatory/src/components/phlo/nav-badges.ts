/** Counts what needs attention, for the numbers beside Runs and Lakehouse in the menu. */
import { environmentServices, serviceHealthTone } from '@/lib/data/api/client'
import { isStanding } from '@/lib/reasons'
import { counted } from '@/lib/words'
import type { NavBadges } from './sidebar'
import type { Activity } from '@/lib/data/api/activity'
import type { ObservatoryServiceList } from '@/lib/data/api/client'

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
): NavBadges {
  const failing = activity ? standingReasons(activity).length : 0
  const down = services ? servicesDown(services).length : 0
  return {
    runs: { count: failing, says: counted(failing, 'problem'), page: '/runs' },
    lakehouse: {
      count: down,
      says: `${counted(down, 'service')} down`,
      page: '/services',
    },
  }
}
