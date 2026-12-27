/** When each job ran, as one line of marks for each job. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { dayAndClock } from '@/lib/time'
import { counted } from '@/lib/words'
import { cn, formatJobLabel } from '@/lib/utils'
import { stateLabel } from '@/components/activity/run-list'
import { groupedBy, overlappingMaintenance } from './evidence'
import { stateOf } from './jobs'
import type { Env } from '@/lib/data/types'
import type { ApiRun } from '@/lib/data/api/pipelines'
import type { JobRow } from './jobs'

/** The time that the grid covers, cut into steps of the same length. */
export type Over = { start: number; step: number }
export const STEPS = 48

/** What each mark looks like. A failure is full height and the rest are lower. */
export const looks = {
  failed: 'h-3 bg-bad',
  worked: 'h-2 bg-sla-ok',
  cancelled: 'h-2 bg-skip-line',
  running: 'h-2 bg-warn-bar',
  waiting: 'h-2 bg-warn-bar',
}

const track =
  'grid h-[22px] grid-cols-[repeat(48,minmax(0,1fr))] items-center gap-0.5 bg-[linear-gradient(to_right,var(--line-soft)_1px,transparent_1px)] bg-[length:12.5%_100%]'
const line =
  'grid min-w-[640px] grid-cols-[132px_minmax(0,1fr)] items-center gap-x-3 border-b border-line-soft px-3 @min-[40rem]/page:grid-cols-[220px_minmax(0,1fr)]'

/** The names stay in sight while the rest scrolls sideways. */
const names = 'sticky left-0 z-10 -ml-3 bg-card py-1 pr-1 pl-3'

const stepOf = (at: string, { start, step }: Over) =>
  Math.floor((Date.parse(at) - start) / step)

export const within = (runs: Array<ApiRun>, over: Over) =>
  runs.filter(({ created_at }) => {
    const index = stepOf(created_at, over)
    return index >= 0 && index < STEPS
  })

export function TimelineGrid({
  rows,
  over,
  env,
  zone,
  windows,
}: {
  rows: Array<JobRow>
  over: Over
  env: Env
  zone: string
  windows: Parameters<typeof overlappingMaintenance>[0]
}) {
  const at = (index: number) => over.start + index * over.step
  const grid = React.useRef<HTMLDivElement>(null)
  // On a phone it does not fit, and what ran last is at its right end.
  React.useLayoutEffect(() => {
    grid.current?.scrollTo({ left: grid.current.scrollWidth })
  }, [over.step])
  return (
    <div
      ref={grid}
      tabIndex={0}
      role="region"
      aria-label="Run timeline grid, scrolls sideways"
      className="shrink-0 overflow-x-auto"
    >
      <div className={cn(line, 'text-xs text-muted-foreground')}>
        <span className={names}>Job</span>
        <div className="grid grid-cols-4 py-1">
          {[0, 12, 24, 36].map((index) => (
            <time key={index}>{dayAndClock(at(index), zone)}</time>
          ))}
        </div>
      </div>
      {windows.length ? (
        <div className={cn(line, 'text-xs text-muted-foreground')}>
          <span className={names}>Planned maintenance</span>
          <div className={track}>
            {Array.from({ length: STEPS }, (_, index) => {
              const [window] = overlappingMaintenance(
                windows,
                at(index),
                at(index + 1),
              )
              return window ? (
                <span
                  key={index}
                  style={{ gridColumn: index + 1 }}
                  title={window.description ?? window.id}
                  className="h-2 rounded-[1px] bg-branch-soft"
                />
              ) : null
            })}
          </div>
        </div>
      ) : null}
      {rows.map(({ job, runs }) => (
        <div key={job.id} className={line}>
          <Link
            to="/pipelines/$jobName"
            params={{ jobName: job.id }}
            search={{ env }}
            title={job.id}
            className={cn(
              names,
              'truncate font-mono text-[12px] text-foreground',
            )}
          >
            {formatJobLabel(job.id)}
          </Link>
          <div className={track} aria-label={`Timeline for ${job.id}`}>
            {[
              ...groupedBy(within(runs, over), (run) =>
                stepOf(run.created_at, over),
              ),
            ].map(([index, held]) => {
              const shown =
                held.find((run) => stateOf(run) === 'failed') ?? held[0]
              const state = stateOf(shown)
              const says = `${dayAndClock(shown.created_at, zone)}: ${stateLabel[state].toLowerCase()}${held.length > 1 ? `, one of ${counted(held.length, 'run')}` : ''}`
              return (
                <Link
                  key={index}
                  to="/runs/$runId"
                  params={{ runId: shown.run_id }}
                  search={{ env }}
                  title={says}
                  aria-label={says}
                  style={{ gridColumn: index + 1, gridRow: 1 }}
                  className={cn('rounded-[1px]', looks[state])}
                />
              )
            })}
          </div>
        </div>
      ))}
    </div>
  )
}
