/** How something went over the last day, once phlo has looked at it often enough to draw it. */
import { Trend } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import type * as React from 'react'

export function DayTrend(props: React.ComponentProps<typeof Trend>) {
  // A line needs two looks at it.
  return props.points.filter((point) => point !== null).length > 1 ? (
    <Trend {...props} />
  ) : (
    <Said>phlo has only just begun to look. It fills up over the day.</Said>
  )
}
