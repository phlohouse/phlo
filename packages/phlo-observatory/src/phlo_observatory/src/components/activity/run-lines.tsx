/** A run's log across the whole page: around the error first, and all of it when wanted. */
import * as React from 'react'
import { MaximizeIcon, MinimizeIcon } from 'lucide-react'
import { getRunLogPage } from '@/lib/data/api/pipelines'
import { preciseClock } from '@/lib/time'
import { logStep, useRunLog } from '@/lib/use-run-log'
import { cn } from '@/lib/utils'
import { counted, number, tableName } from '@/lib/words'
import { RunLogsPanel } from '@/components/pipelines/run-logs'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Segmented } from '@/components/ui/toggle-group'
import type { RunLine, RunLines } from '@/lib/data/api/activity'
import type { LogView } from '@/lib/use-run-log'
import type { Env } from '@/lib/data/types'

type View = LogView | 'raw'

function LineRow({
  line,
  zone,
  many,
  target,
  needle,
  onPlace,
}: {
  line: RunLine
  zone: string
  many: boolean
  target: boolean
  needle: string
  onPlace?: (line: number) => void
}) {
  const [open, setOpen] = React.useState(false)
  const bad = line.level === 'error'
  const where = many ? tableName(line.source) : (line.stage ?? 'run')
  return (
    <li
      id={`line-${line.number}`}
      data-target={target || undefined}
      className={cn(
        'grid grid-cols-[48px_minmax(0,1fr)] gap-x-4 px-4 py-[3px] [contain-intrinsic-size:auto_24px] [content-visibility:auto] lg:px-7',
        many
          ? 'md:grid-cols-[52px_96px_minmax(64px,220px)_minmax(0,1fr)]'
          : 'md:grid-cols-[52px_96px_minmax(64px,100px)_minmax(0,1fr)]',
        bad && 'bg-bad-wash text-bad-ink',
        line.level === 'warning' && 'bg-warn-wash text-warn-ink',
        line.level === 'debug' && 'text-muted-foreground',
      )}
    >
      {onPlace ? (
        <button
          type="button"
          onClick={() => onPlace(line.number)}
          aria-label={`Show line ${line.number} where it was written`}
          className="cursor-pointer text-right text-link hover:underline"
        >
          {line.number}
        </button>
      ) : (
        <span className="text-right text-muted-foreground select-none">
          {line.number}
        </span>
      )}
      <span className="hidden text-muted-foreground md:inline">
        {preciseClock(line.at, zone)}
      </span>
      <span className="hidden truncate md:inline" title={line.source}>
        {where}
      </span>
      <span className="min-w-0 break-words whitespace-pre-wrap">
        {line.level === 'error' || line.level === 'warning' ? (
          <span className="sr-only">{line.level}: </span>
        ) : null}
        <Marked text={line.text} needle={needle} />
        {line.detail ? (
          <>
            {' '}
            <button
              type="button"
              aria-expanded={open}
              onClick={() => setOpen((shown) => !shown)}
              className="cursor-pointer text-link hover:underline"
            >
              {open
                ? 'Show less'
                : counted(line.detail.split('\n').length - 1, 'more line')}
            </button>
            {open ? <span className="mt-1 block">{line.detail}</span> : null}
          </>
        ) : null}
      </span>
    </li>
  )
}

function Marked({ text, needle }: { text: string; needle: string }) {
  const at = needle ? text.toLowerCase().indexOf(needle) : -1
  if (at < 0) return <>{text}</>
  return (
    <>
      {text.slice(0, at)}
      <mark className="rounded-sm bg-warn-soft text-warn-ink">
        {text.slice(at, at + needle.length)}
      </mark>
      {text.slice(at + needle.length)}
    </>
  )
}

type RunLogProps = {
  env: Env
  runId: string
  jobId: string
  zone: string
  /** Whether the run loads several tables, so lines say which they are about. */
  many: boolean
  finished: boolean
  /** Whether phlo kept the lines of this run itself. */
  recorded: boolean
  full: boolean
  onFull: (full: boolean) => void
}

export function RunLog({
  env,
  runId,
  jobId,
  zone,
  many,
  finished,
  recorded,
  full,
  onFull,
}: RunLogProps) {
  const [view, setView] = React.useState<View>(
    recorded || !finished ? 'error' : 'raw',
  )
  const [debug, setDebug] = React.useState(false)
  const [text, setText] = React.useState('')
  const [line, setLine] = React.useState<number | null>(null)
  const q = text.trim()
  const reading = useRunLog(
    env,
    runId,
    view === 'raw' ? null : { view, q, debug, line },
    finished,
  )
  const { log } = reading
  return (
    <section
      aria-labelledby="log-heading"
      className="flex min-h-0 flex-1 flex-col"
    >
      <div className="sticky top-0 z-10 flex flex-wrap items-center gap-2.5 border-y border-line bg-card px-4 py-2 lg:px-7">
        <h2 id="log-heading" className="m-0 text-sm font-medium">
          Logs
        </h2>
        <span
          aria-live="polite"
          className="mr-auto text-[12.5px] text-muted-foreground"
        >
          {view !== 'raw' && log ? linesIn(log, q) : ''}
        </span>
        {view === 'raw' ? null : (
          <>
            <label className="flex cursor-pointer items-center gap-1.5 text-[12.5px] text-text-3">
              <input
                type="checkbox"
                checked={debug}
                onChange={(event) => setDebug(event.target.checked)}
              />
              Debug lines
            </label>
            <Input
              type="search"
              aria-label="Search the log"
              placeholder={
                log ? `Search ${counted(log.total, 'line')}` : 'Search'
              }
              value={text}
              onChange={(event) => setText(event.target.value)}
              className="h-8 w-full sm:w-[260px]"
            />
          </>
        )}
        <Segmented
          aria-label="Which lines to show"
          value={view}
          onValueChange={(next) => {
            setLine(null)
            setView(next)
          }}
          options={[
            {
              value: 'error',
              label: log && !log.first_error ? 'Latest' : 'Around the error',
            },
            { value: 'problems', label: 'Problems' },
            { value: 'all', label: 'All' },
            { value: 'raw', label: 'Raw output' },
          ]}
        />
        <Button variant="outline" onClick={() => onFull(!full)}>
          {full ? <MinimizeIcon /> : <MaximizeIcon />}
          {full ? 'Show the run' : 'Fill the page'}
        </Button>
      </div>
      {view === 'raw' ? (
        <RawLog env={env} runId={runId} jobId={jobId} />
      ) : (
        <Lines
          reading={reading}
          zone={zone}
          many={many}
          target={line}
          needle={q.toLowerCase()}
          nothing={nothingSays(view, q, finished)}
          onPlace={
            q || view === 'problems'
              ? (place) => {
                  setLine(place)
                  setText('')
                  setView('all')
                }
              : undefined
          }
        />
      )}
    </section>
  )
}

const linesIn = (log: RunLines, q: string) =>
  q
    ? `${number(log.matching)} of ${counted(log.total, 'line')}`
    : [
        counted(log.total, 'line'),
        log.errors ? counted(log.errors, 'error') : '',
        log.warnings ? counted(log.warnings, 'warning') : '',
      ]
        .filter(Boolean)
        .join(', ')

function nothingSays(view: View, q: string, finished: boolean) {
  if (q) return `No line says "${q}".`
  if (view === 'problems') return 'No errors or warnings.'
  return finished
    ? 'phlo has no lines of this run. Raw output shows what the orchestrator kept.'
    : 'Nothing has been written yet.'
}

function Lines({
  reading: { log, busy, error, following, earlier, later },
  zone,
  many,
  target,
  needle,
  nothing,
  onPlace,
}: {
  reading: ReturnType<typeof useRunLog>
  zone: string
  many: boolean
  target: number | null
  needle: string
  nothing: string
  onPlace?: (line: number) => void
}) {
  const list = React.useRef<HTMLOListElement>(null)
  React.useEffect(() => {
    if (!busy && target !== null)
      list.current
        ?.querySelector('[data-target]')
        ?.scrollIntoView({ block: 'center' })
  }, [busy, target])
  return (
    <div
      aria-busy={busy}
      className={cn(
        'min-h-24 flex-1 bg-sunken pb-6 font-mono text-[12.5px] leading-[1.5]',
        busy && 'opacity-60',
      )}
    >
      {error ? (
        <p
          role="alert"
          className="m-0 px-4 py-3 font-sans text-[13px] text-bad-text lg:px-7"
        >
          {error}
        </p>
      ) : null}
      {log?.earlier ? (
        <MoreLines onClick={earlier}>
          Show {number(Math.min(logStep, log.earlier))} earlier lines (
          {number(log.earlier)} hidden)
        </MoreLines>
      ) : null}
      {log?.items.length ? (
        <ol ref={list} aria-label="Log lines" className="m-0 list-none p-0">
          {log.items.map((line) => (
            <LineRow
              key={line.number}
              line={line}
              zone={zone}
              many={many}
              target={line.number === target}
              needle={needle}
              onPlace={onPlace}
            />
          ))}
        </ol>
      ) : busy ? null : (
        <p className="m-0 px-4 py-5 font-sans text-[13px] text-text-3 lg:px-7">
          {nothing}
        </p>
      )}
      {log?.later ? (
        <MoreLines onClick={later}>
          Show {number(Math.min(logStep, log.later))} later lines
        </MoreLines>
      ) : null}
      {following ? (
        <p className="m-0 px-4 pt-3 font-sans text-[12.5px] text-muted-foreground lg:px-7">
          Still running. New lines show up here.
        </p>
      ) : null}
    </div>
  )
}

function MoreLines({
  onClick,
  children,
}: {
  onClick: () => Promise<void>
  children: React.ReactNode
}) {
  const [busy, setBusy] = React.useState(false)
  return (
    <button
      type="button"
      disabled={busy}
      onClick={() => {
        setBusy(true)
        void onClick().finally(() => setBusy(false))
      }}
      className="block h-[30px] w-full cursor-pointer border-y border-line-soft text-center text-link hover:bg-soft disabled:opacity-60"
    >
      {busy ? 'Reading…' : children}
    </button>
  )
}

type RawEvents = Awaited<ReturnType<typeof getRunLogPage>>

/** What the orchestrator kept: its own events, and all the run printed. */
function RawLog({
  env,
  runId,
  jobId,
}: {
  env: Env
  runId: string
  jobId: string
}) {
  const [events, setEvents] = React.useState<RawEvents | null>()
  React.useEffect(() => {
    let wanted = true
    getRunLogPage({ data: { env, id: jobId, run: runId } }).then(
      (page) => {
        if (wanted) setEvents(page)
      },
      () => {
        if (wanted) setEvents(null)
      },
    )
    return () => {
      wanted = false
    }
  }, [env, jobId, runId])
  if (events === undefined)
    return (
      <p
        role="status"
        className="m-0 px-4 py-5 text-[13px] text-text-3 lg:px-7"
      >
        Reading what the orchestrator kept…
      </p>
    )
  return (
    <RunLogsPanel
      runId={runId}
      events={events}
      loadPage={(cursor, signal) =>
        getRunLogPage({ data: { env, id: jobId, run: runId, cursor }, signal })
      }
    />
  )
}
