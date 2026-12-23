/** Every run by team and time: how busy it was, and where runs failed. */
import * as React from 'react'
import { clock, day } from '@/lib/time'
import { cn } from '@/lib/utils'
import { counted, number, teamName } from '@/lib/words'
import type { Activity } from '@/lib/data/api/activity'

const shownTeams = 12

/** Four strengths of green, by how many runs a cell has next to the busiest one. */
function strength(runs: number, most: number) {
  if (!runs) return 'var(--soft)'
  const step = Math.ceil((4 * Math.sqrt(runs)) / Math.sqrt(most))
  return `color-mix(in oklab, var(--ok-bar) ${[28, 45, 65, 90][step - 1] ?? 90}%, var(--card))`
}

export type GridPick = { team: string; start?: string; end?: string }

export function TeamGrid({
  activity,
  zone,
  picked,
  onPick,
}: {
  activity: Activity
  zone: string
  picked: Partial<GridPick>
  onPick: (pick: GridPick) => void
}) {
  const [all, setAll] = React.useState(false)
  const width = activity.bucket_seconds * 1000
  const begin = Date.parse(activity.buckets_since)
  const count = activity.teams[0]?.buckets.length ?? 0
  const at = (index: number) => begin + index * width
  const hourly = activity.bucket_seconds === 3600
  // Teams with failures first when there are too many to show, so none is hidden.
  const failed = (team: Activity['teams'][number]) =>
    team.buckets.reduce((sum, bucket) => sum + bucket.failed, 0)
  const ordered = activity.teams.toSorted((a, b) => failed(b) - failed(a))
  const teams = all ? ordered : ordered.slice(0, shownTeams)
  const most = Math.max(
    1,
    ...activity.teams.flatMap((team) => team.buckets.map((b) => b.runs)),
  )
  // The first hour comes round again as the last, so it is told apart by its day.
  const label = (index: number) =>
    hourly && index > 0
      ? clock(at(index), zone)
      : activity.bucket_seconds < 86_400
        ? `${day(at(index), zone)}, ${clock(at(index), zone)}`
        : day(at(index), zone)
  // About eight labels fit under the grid whatever it covers.
  const every = hourly ? 3 : 4
  const grid = {
    gridTemplateColumns: `minmax(72px, 110px) repeat(${count}, minmax(14px, 1fr)) 56px`,
  }
  return (
    <div className="overflow-x-auto">
      <div
        role="table"
        aria-label="Runs by team and time"
        className="min-w-[640px]"
      >
        {teams.map((team) => (
          <div
            key={team.team}
            role="row"
            className="grid items-center gap-[3px] pb-1.5"
            style={grid}
          >
            <span role="rowheader" className="min-w-0 pr-2">
              <button
                type="button"
                aria-pressed={picked.team === team.team && !picked.start}
                onClick={() => onPick({ team: team.team })}
                title={team.team}
                className={cn(
                  'block max-w-full cursor-pointer truncate rounded text-[13px] hover:underline',
                  picked.team === team.team && 'font-medium text-link',
                )}
              >
                {teamName(team.team)}
              </button>
            </span>
            {team.buckets.map((bucket, index) => {
              const start = new Date(at(index)).toISOString()
              const says = `${teamName(team.team)}, ${label(index)}: ${counted(bucket.runs, 'run')}${bucket.failed ? `, ${number(bucket.failed)} failed` : ''}`
              const on = picked.team === team.team && picked.start === start
              return (
                <span role="cell" key={start}>
                  <button
                    type="button"
                    disabled={!bucket.runs}
                    aria-label={says}
                    aria-pressed={on}
                    title={says}
                    onClick={() =>
                      onPick({
                        team: team.team,
                        start,
                        end: new Date(at(index + 1)).toISOString(),
                      })
                    }
                    className={cn(
                      'flex h-[26px] w-full cursor-pointer items-center justify-center rounded text-[11px] font-medium disabled:cursor-default',
                      bucket.failed &&
                        'border border-bad bg-bad-soft text-bad-ink',
                      on && 'outline-2 outline-offset-1 outline-ring',
                    )}
                    style={
                      bucket.failed
                        ? undefined
                        : { background: strength(bucket.runs, most) }
                    }
                  >
                    {bucket.failed || null}
                  </button>
                </span>
              )
            })}
            <span
              role="cell"
              className="text-right font-mono text-xs text-muted-foreground"
            >
              {number(team.runs)}
            </span>
          </div>
        ))}
        <div
          aria-hidden
          className="grid gap-[3px] font-mono text-[11.5px] text-muted-foreground"
          style={grid}
        >
          <span />
          {Array.from({ length: count }, (_, index) => (
            <span key={index} className="overflow-visible whitespace-nowrap">
              {index % every === 0
                ? hourly
                  ? clock(at(index), zone).slice(0, 2)
                  : day(at(index), zone)
                : ''}
            </span>
          ))}
          <span className="text-right">Runs</span>
        </div>
      </div>
      {activity.teams.length > shownTeams ? (
        <button
          type="button"
          onClick={() => setAll((before) => !before)}
          className="mt-2 cursor-pointer text-[13px] text-link"
        >
          {all
            ? 'Show fewer teams'
            : `Show ${counted(activity.teams.length - shownTeams, 'more team')}`}
        </button>
      ) : null}
    </div>
  )
}

export function GridLegend() {
  return (
    <div
      aria-hidden
      className="flex items-center gap-1.5 text-[12.5px] text-muted-foreground"
    >
      Few
      <span className="flex gap-0.5">
        {[1, 4, 9, 16].map((runs) => (
          <span
            key={runs}
            className="size-2.5 rounded-[3px]"
            style={{ background: strength(runs, 16) }}
          />
        ))}
      </span>
      Many
      <span className="ml-3 size-2.5 rounded-[3px] border border-bad bg-bad-soft" />
      Some failed
    </div>
  )
}
