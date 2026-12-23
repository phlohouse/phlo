/** Counts what needs attention, for the numbers beside Runs and Lakehouse in the menu. */
import { environmentServices, serviceHealthTone } from '@/lib/data/api/client'
import { counted } from '@/lib/words'
import type { NavBadges } from './sidebar'
import type { Activity } from '@/lib/data/api/activity'
import type { ObservatoryServiceList } from '@/lib/data/api/client'

/** The reasons that still stop tables from loading. */
export const standingReasons = (activity: Activity) =>
  activity.reasons.filter((reason) => reason.stopped_count > 0)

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
    runs: { count: failing, says: counted(failing, 'problem') },
    lakehouse: { count: down, says: `${counted(down, 'service')} down` },
  }
}
