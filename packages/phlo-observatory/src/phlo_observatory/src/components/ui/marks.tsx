/** Small drawings of how something went over time. Colour is only for what went wrong. */
import { cn } from '@/lib/utils'
import type * as React from 'react'

export type MarkTone = 'ok' | 'bad' | 'warn' | 'now' | 'none'
export type Mark = { tone: MarkTone; says: string }

// The height says it too, for people who do not see the colour.
const looks: Record<MarkTone, string> = {
  ok: 'h-2 bg-border-strong',
  warn: 'h-3 bg-warn',
  bad: 'h-3 bg-bad',
  now: 'h-2 border border-chart-line',
  none: 'h-0.5 bg-border-strong',
}

/** How many of the last loads are shown. */
export const PLACES = 24

/** One thin mark for each load, or for each stretch of time, with the newest on the right. */
export function Marks({
  label,
  marks,
  places = PLACES,
  className,
}: {
  /** What they say all together, since the marks are only looked at. */
  label: string
  marks: ReadonlyArray<Mark>
  /** Empty places come first when there are fewer. */
  places?: number
  className?: string
}) {
  const empty = Math.max(0, places - marks.length)
  return (
    <span
      role="img"
      aria-label={label}
      className={cn('flex h-3 shrink-0 items-center gap-0.5', className)}
    >
      {Array.from({ length: empty }, (_, index) => (
        <span key={`empty-${index}`} className={cn('w-[3px]', looks.none)} />
      ))}
      {marks.map((mark, index) => (
        <span
          key={index}
          title={mark.says}
          className={cn('w-[3px]', looks[mark.tone])}
        />
      ))}
    </span>
  )
}

const signs: Record<MarkTone, string> = {
  ok: 'rounded-full bg-ok',
  bad: 'rounded-[1px] bg-bad',
  warn: 'rotate-45 rounded-[1px] bg-warn',
  now: 'rounded-full border-2 border-primary',
  none: 'rounded-full bg-faint',
}

/** How one thing is doing now. Each state has a shape of its own besides its colour. */
export const StateMark = ({ tone }: { tone: MarkTone }) => (
  <span
    aria-hidden
    className={cn('inline-block size-2 shrink-0', signs[tone])}
  />
)

const fills: Record<MarkTone, string> = {
  ok: 'bg-bar',
  now: 'bg-bar',
  none: 'bg-bar',
  warn: 'bg-warn',
  bad: 'bg-bad',
}

/** How full something is, from 0 to 1. The number stands beside it in words. */
export const Meter = ({
  share,
  tone,
  className,
}: {
  share: number
  tone: MarkTone
  className?: string
}) => (
  <span
    aria-hidden
    className={cn(
      'block h-1.5 w-24 shrink-0 overflow-hidden rounded-full bg-line',
      className,
    )}
  >
    <span
      className={cn('block h-full', fills[tone])}
      style={{ width: `${100 * Math.min(1, Math.max(0, share))}%` }}
    />
  </span>
)

/** How much of something long is over, across all the room there is. */
export function ProgressBar({
  label,
  share,
  bad,
}: {
  label: string
  /** What is over, from 0 to 1, and the part of the whole that went wrong. */
  share: number
  bad: number
}) {
  const part = (value: number) => ({ width: `${100 * value}%` })
  return (
    <span
      role="progressbar"
      aria-label={label}
      aria-valuenow={Math.floor(100 * share)}
      className="flex h-2 overflow-hidden rounded-full bg-line"
    >
      <span className="bg-primary" style={part(share - bad)} />
      {bad ? <span className="min-w-1 bg-bad" style={part(bad)} /> : null}
    </span>
  )
}

export type PartMark = Mark & {
  key: string
  /** Where it leads. */
  href?: string
}
export type PartRow = {
  key: string
  label?: string
  /** Null where there is nothing, such as the 31st of June. */
  marks: ReadonlyArray<PartMark | null>
}

const squares: Record<MarkTone, string> = {
  ok: 'bg-bar',
  warn: 'bg-warn',
  bad: 'bg-bad',
  now: 'border-2 border-primary',
  none: 'border border-border-strong',
}

/** A square for each of hundreds of parts. The keyboard only stops at those that went wrong or run. */
export function PartGrid({
  label,
  rows,
  onOpen,
}: {
  label: string
  rows: ReadonlyArray<PartRow>
  onOpen: (href: string) => void
}) {
  const open = (event: React.MouseEvent<HTMLAnchorElement>) => {
    const href = event.currentTarget.getAttribute('href')
    if (!href || event.metaKey || event.ctrlKey || event.shiftKey) return
    event.preventDefault()
    onOpen(href)
  }
  return (
    <ul aria-label={label} className="m-0 flex list-none flex-col gap-0.5 p-0">
      {rows.map((row) => (
        <li key={row.key} className="flex items-start gap-2">
          {row.label ? (
            <span className="w-[60px] shrink-0 text-[11.5px] leading-3 text-muted-foreground tabular-nums">
              {row.label}
            </span>
          ) : null}
          <span className="flex min-w-0 flex-wrap gap-0.5">
            {row.marks.map((mark, index) =>
              mark ? (
                <a
                  key={mark.key}
                  href={mark.href}
                  onClick={open}
                  title={mark.says}
                  aria-label={mark.says}
                  tabIndex={
                    mark.tone === 'bad' || mark.tone === 'now' ? undefined : -1
                  }
                  className={cn(
                    'size-3 rounded-[2px] outline-none focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring',
                    mark.href && 'hover:opacity-70',
                    squares[mark.tone],
                  )}
                />
              ) : (
                <span key={index} className="size-3" />
              ),
            )}
          </span>
        </li>
      ))}
    </ul>
  )
}

export type SpanBar = {
  name: string
  /** Where it starts and how long it is, as shares of the whole. Null when it did not run. */
  from: number | null
  length: number
  bad?: boolean
  /** How long it took, or that it did not run. */
  took: string
}

/** One bar below the other for things that follow each other, each where it ran. */
export function SpanBars({
  label,
  bars,
}: {
  label: string
  bars: ReadonlyArray<SpanBar>
}) {
  return (
    <ol aria-label={label} className="m-0 list-none p-0 text-[13px]">
      {bars.map(({ name, from, length, bad, took }) => (
        <li
          key={name}
          className={cn(
            'grid h-5 grid-cols-[minmax(0,110px)_minmax(0,1fr)_84px] items-center gap-3',
            from === null && 'text-muted-foreground',
          )}
        >
          <span className="truncate" title={name}>
            {name}
          </span>
          <span
            aria-hidden
            className="relative h-3 before:absolute before:inset-x-0 before:top-1/2 before:h-px before:bg-line"
          >
            {from === null ? null : (
              <span
                className={cn(
                  'absolute inset-y-0 min-w-1 rounded-[2px]',
                  bad ? 'bg-bad' : 'bg-bar',
                )}
                style={{ left: `${from * 100}%`, width: `${length * 100}%` }}
              />
            )}
          </span>
          <span className={cn('text-right', bad && 'text-bad-text')}>
            {took}
          </span>
        </li>
      ))}
    </ol>
  )
}

export type Tick = { at: number; label: string }

/** Words under a drawing, each at its share of the width. */
function Axis({ ticks }: { ticks: ReadonlyArray<Tick> }) {
  return (
    <span aria-hidden className="relative mt-0.5 block h-3.5">
      {ticks.map(({ at, label }) => (
        <span
          key={`${at}:${label}`}
          className={cn(
            'absolute text-[11px] leading-none whitespace-nowrap text-muted-foreground',
            at >= 1 && '-translate-x-full',
          )}
          style={{ left: `${Math.min(1, at) * 100}%` }}
        >
          {label}
        </span>
      ))}
    </span>
  )
}

export type ColumnBar = {
  value: number
  /** The part of it that failed. */
  bad?: number
  says: string
}

const tones = {
  primary: { fill: 'bg-primary', line: 'var(--primary)' },
  quiet: { fill: 'bg-bar', line: 'var(--chart-line)' },
  bad: { fill: 'bg-bad', line: 'var(--bad)' },
  warn: { fill: 'bg-warn', line: 'var(--warn)' },
}

function Bar({
  bar,
  most,
  fill,
}: {
  bar: ColumnBar
  most: number
  fill: string
}) {
  const height = (value: number) => `${(100 * value) / most}%`
  const bad = bar.bad ?? 0
  return (
    <span className="flex h-full w-full flex-col justify-end">
      <span
        className={cn('min-h-px w-full', bar.value ? fill : 'bg-border-strong')}
        style={{ height: height(Math.max(0, bar.value - bad)) }}
      />
      {bad ? (
        <span
          className="min-h-[3px] w-full bg-bad"
          style={{ height: height(bad) }}
        />
      ) : null}
    </span>
  )
}

/** Standing bars in the order of time or size. Each can be a button that narrows the page to it. */
export function ColumnBars({
  label,
  bars,
  top = 0,
  ticks = [],
  tone = 'primary',
  picked,
  onPick,
  className,
}: {
  label: string
  bars: ReadonlyArray<ColumnBar>
  /** What a full bar stands for, such as 100%. Without it, the largest value. */
  top?: number
  ticks?: ReadonlyArray<Tick>
  tone?: keyof typeof tones
  picked?: number
  onPick?: (index: number) => void
  className?: string
}) {
  const most = Math.max(
    1e-9,
    top,
    ...bars.map(({ value, bad }) => Math.max(value, bad ?? 0)),
  )
  const drawn = bars.map((bar, index) => {
    const body = <Bar bar={bar} most={most} fill={tones[tone].fill} />
    const dim = picked !== undefined && picked >= 0 && picked !== index
    return onPick ? (
      <button
        key={index}
        type="button"
        title={bar.says}
        aria-label={bar.says}
        aria-pressed={picked === index}
        disabled={!bar.value}
        onClick={() => onPick(index)}
        className={cn(
          'h-full min-w-0 flex-1 cursor-pointer outline-none focus-visible:outline-2 focus-visible:outline-ring enabled:hover:opacity-80 disabled:cursor-default',
          dim && 'opacity-40',
        )}
      >
        {body}
      </button>
    ) : (
      <span
        key={index}
        title={bar.says}
        className={cn('h-full min-w-0 flex-1', dim && 'opacity-40')}
      >
        {body}
      </span>
    )
  })
  return (
    <span className="block min-w-0">
      <span
        role={onPick ? 'group' : 'img'}
        aria-label={label}
        className={cn('flex h-12 items-end gap-0.5', className)}
      >
        {drawn}
      </span>
      {ticks.length ? <Axis ticks={ticks} /> : null}
    </span>
  )
}

/** A line over time, filled to nought, which shows once a point is below it. A gap stays a gap. */
export function Trend({
  label,
  points,
  ticks = [],
  tone = 'primary',
  most,
}: {
  label: string
  points: ReadonlyArray<number | null>
  ticks?: ReadonlyArray<Tick>
  tone?: keyof typeof tones
  /** What the top stands for. The largest one when it is left out. */
  most?: number
}) {
  const top = Math.max(1e-9, most ?? 0, ...points.map((point) => point ?? 0))
  const bottom = Math.min(0, ...points.map((point) => point ?? 0))
  const up = (value: number) => 100 - (96 * (value - bottom)) / (top - bottom)
  const nought = up(0)
  const across = (index: number) =>
    points.length > 1 ? (100 * index) / (points.length - 1) : 0
  const pieces: Array<Array<[number, number]>> = [[]]
  points.forEach((point, index) => {
    if (point === null) pieces.push([])
    else pieces.at(-1)?.push([across(index), up(point)])
  })
  return (
    <span className="block min-w-0">
      <svg
        role="img"
        aria-label={label}
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        className="block h-16 w-full"
      >
        {bottom < 0 ? (
          <line
            x2={100}
            y1={nought}
            y2={nought}
            stroke="var(--chart-line)"
            vectorEffect="non-scaling-stroke"
          />
        ) : null}
        {pieces
          .filter((piece) => piece.length)
          .map((piece) => {
            const [first] = piece
            // One reading alone still shows, as a short line.
            const line = (
              piece.length > 1 ? piece : [first, [first[0] + 0.6, first[1]]]
            )
              .map(([x, y]) => `${x},${y}`)
              .join(' ')
            const last = piece.at(-1) ?? first
            return (
              <g key={first[0]}>
                <polygon
                  points={`${first[0]},${nought} ${line} ${last[0]},${nought}`}
                  fill={tones[tone].line}
                  opacity={0.12}
                />
                <polyline
                  points={line}
                  fill="none"
                  stroke={tones[tone].line}
                  strokeWidth={1.5}
                  vectorEffect="non-scaling-stroke"
                />
              </g>
            )
          })}
      </svg>
      {ticks.length ? <Axis ticks={ticks} /> : null}
    </span>
  )
}
