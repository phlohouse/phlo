/** The graphs on Home: a metric by day, or split by something. */
import { changeWords, dayWords } from '@/lib/home-day'
import {
  graphTitle,
  rangeWords,
  shownWords,
  stepNames,
  valueWords,
} from '@/lib/home-graphs'
import { cn } from '@/lib/utils'
import { Bars } from '@/components/ui/bars'
import { ColumnBars } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import type * as React from 'react'
import type { HomeGraphView } from '@/lib/data/api/home-graphs'

const columns: Record<number, string> = {
  1: '',
  2: 'grid-cols-2',
  3: 'grid-cols-2 @min-[900px]:grid-cols-3',
  4: 'grid-cols-2 @min-[900px]:grid-cols-4',
  5: 'grid-cols-2 @min-[900px]:grid-cols-3',
  6: 'grid-cols-2 @min-[900px]:grid-cols-3',
}

/** Graphs by day next to each other, with lines between them. */
export const DailyGrid = ({
  count,
  children,
}: {
  count: number
  children: React.ReactNode
}) => (
  <div className="overflow-hidden border-t border-line-soft">
    <div
      className={cn(
        '-mt-px -ml-px grid *:min-w-0 *:border-t *:border-l *:border-line-soft *:px-3 *:py-2',
        columns[count] ?? columns[4],
      )}
    >
      {children}
    </div>
  </div>
)

const Uncounted = ({ said }: { said: string | null }) => (
  <Said tone={said ? 'warn' : undefined}>
    {said ? `It could not be counted. ${said}` : 'No numbers yet.'}
  </Said>
)

/** The newest day's number, above a bar for each day. */
export function DailyGraph({
  view,
  today,
  titled = true,
}: {
  view: HomeGraphView
  today: string
  /** Without one, only the day of the number. */
  titled?: boolean
}) {
  const { by_day: days, said } = view
  const title = graphTitle(view)
  const [first, last] = [days.at(0), days.at(-1)]
  const nameClass = 'truncate text-[12.5px] text-muted-foreground'
  if (!first || !last)
    return (
      <>
        {titled ? <div className={nameClass}>{title}</div> : null}
        <Uncounted said={said} />
      </>
    )
  const words = valueWords(view)
  const on = (at: string) => dayWords(at, today)
  return (
    <>
      <div className={nameClass}>
        {titled ? `${title}, ` : ''}
        {on(last.day)}
      </div>
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="text-lg font-semibold tabular-nums">
          {words(last.value ?? 0)}
        </span>
        <span className="text-[12.5px] text-muted-foreground">
          {changeWords(days, today)}
        </span>
      </div>
      <ColumnBars
        label={`${title} by day`}
        className="mt-1.5 h-10 @min-[900px]:h-16"
        tone="quiet"
        bars={days.map(({ day: at, value }) => ({
          value: Math.max(0, value ?? 0),
          says: `${on(at)}: ${value === null ? 'no rows' : words(value)}`,
        }))}
        ticks={
          days.length > 1
            ? [
                { at: 0, label: dayWords(first.day, first.day) },
                { at: 1, label: dayWords(last.day, last.day) },
              ]
            : []
        }
      />
    </>
  )
}

/** Beside the title: how many of the parts these are, and the days where the title has none. */
export function splitAside(view: HomeGraphView) {
  const days = view.graph.title && view.days ? `${view.days} days` : null
  return [shownWords(view), days].filter(Boolean).join(', ') || undefined
}

/** A bar for each part. Hours, and other steps that follow on each other, stand side by side. */
export function SplitGraph({ view }: { view: HomeGraphView }) {
  const { parts, steps, said } = view
  if (!parts.length) return <Uncounted said={said} />
  const words = valueWords(view)
  const title = graphTitle(view)
  if (steps)
    return (
      <>
        <p className="m-0 text-[12.5px] text-muted-foreground">
          {rangeWords(view)}
        </p>
        <ColumnBars
          label={title}
          className="mt-1.5 h-[72px]"
          tone="quiet"
          bars={parts.map(({ name, value }) => ({
            value: Math.max(0, value ?? 0),
            says: `${name}: ${value === null ? 'no rows' : words(value)}`,
          }))}
          ticks={stepNames(parts)}
        />
      </>
    )
  return (
    <Bars label={title} rows={parts} name="name" value="value" says={words} />
  )
}
