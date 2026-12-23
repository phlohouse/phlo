/** What a change does, one point below the other, each with more about it. */
import { StateMark } from '@/components/ui/marks'
import { markOf } from '@/lib/marks'
import type { Tone } from '@/lib/data/types'

type Point = { key: string; words: string; more?: string; tone?: Tone }

export function PointList({ points }: { points: Array<Point> }) {
  return (
    <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
      {points.map(({ key, words, more, tone = 'info' }) => (
        <li key={key} className="flex items-baseline gap-2">
          <StateMark tone={markOf(tone)} />
          <span className="min-w-0">
            {words}
            {more ? (
              <span className="block text-[12.5px] text-muted-foreground">
                {more}
              </span>
            ) : null}
          </span>
        </li>
      ))}
    </ul>
  )
}
