/** The stretches of time the runs pages look back over, in words. */
import type { ActivityRange } from './data/api/activity'

export const rangeWords: Record<ActivityRange, string> = {
  '24h': 'in the last 24 hours',
  '7d': 'in the last 7 days',
  '30d': 'in the last 30 days',
}
export const rangeOptions = [
  { value: '24h', label: '24 hours' },
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
] as const
