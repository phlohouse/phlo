/** Beside a notebook: what it reads, what it holds, when it runs by itself, and where it is kept. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import {
  getNotebookLineage,
  getNotebookRuns,
} from '@/lib/data/api/notebook-publish'
import { describeCron, outline } from '@/lib/notebook'
import { moment, useTimeZone } from '@/lib/time'
import { counted } from '@/lib/words'
import { Dot, Mono } from '@/components/phlo/status'
import { Button } from '@/components/ui/button'
import { Facts } from '@/components/ui/facts'
import { Fold } from '@/components/ui/fold'
import { Heading } from '@/components/ui/heading'
import { Said } from '@/components/ui/notice'
import { SidePanel } from '@/components/ui/side'
import { IfPage } from '@/components/phlo/if-page'
import type { CellState, NotebookCell } from '@/lib/notebook'
import type {
  LineageAsset,
  NotebookRun,
  NotebookRuns,
} from '@/lib/data/api/notebook-publish'
import type { KernelVariable, NotebookSchedule } from '@/lib/data/api/notebooks'

/** Whole-notebook runs, from "Run it now" and the schedule, refreshed while one runs. */
export function useNotebookRuns(env: string, path: string) {
  const [runs, setRuns] = React.useState<NotebookRuns | null>(null)
  const [tick, setTick] = React.useState(0)
  const refresh = React.useCallback(() => setTick((value) => value + 1), [])
  React.useEffect(() => {
    let live = true
    getNotebookRuns({ data: { env, path } }).then(
      (result) => live && setRuns(result),
      () => live && setRuns({ items: [], schedules_enabled: false }),
    )
    return () => {
      live = false
    }
  }, [env, path, tick])
  const running = runs?.items.some((run) => run.status === 'running') ?? false
  React.useEffect(() => {
    if (!running) return
    const timer = setInterval(refresh, 3000)
    return () => clearInterval(timer)
  }, [running, refresh])
  return { runs, refresh, running }
}

function Part({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <section className="flex min-w-0 flex-col items-start gap-2.5">
      <Heading level={2}>{title}</Heading>
      {children}
    </section>
  )
}

const lastTwo = (relation: string) =>
  relation.toLowerCase().split('.').slice(-2).join('.')

/** The tables the SQL cells read. A wrong number is put right there, not in the notebook. */
function Reads({ env, reads }: { env: string; reads: ReadonlyArray<string> }) {
  const [found, setFound] = React.useState<Array<LineageAsset>>([])
  const key = reads.join('\n')
  React.useEffect(() => {
    if (!key) return
    let live = true
    getNotebookLineage({ data: { env, tables: key.split('\n') } }).then(
      (result) => live && setFound(result.items),
      // The names are still listed.
      () => undefined,
    )
    return () => {
      live = false
    }
  }, [env, key])
  return (
    <Part title="Tables it reads">
      {reads.length ? (
        <ul className="m-0 flex max-w-full list-none flex-col gap-1.5 p-0 font-mono text-[12.5px]">
          {reads.map((table) => {
            const asset = found.find(
              ({ relation }) =>
                relation && lastTwo(relation) === lastTwo(table),
            )
            return (
              <li key={table} className="min-w-0" title={table}>
                {asset ? (
                  <Link
                    to="/assets/$assetId"
                    params={{ assetId: asset.id }}
                    search={{ env }}
                    className="block truncate"
                  >
                    {table}
                  </Link>
                ) : (
                  <span className="block truncate">{table}</span>
                )}
                {asset?.transform ? (
                  <IfPage name="models">
                    <Link
                      to="/models"
                      search={{ env, model: asset.id }}
                      className="font-sans"
                    >
                      Wrong numbers? Fix them at the source
                    </Link>
                  </IfPage>
                ) : null}
              </li>
            )
          })}
        </ul>
      ) : (
        <Said>None yet. Pick one under Tables, or write some SQL.</Said>
      )}
    </Part>
  )
}

/** "(40, 3)" as "40 rows, 3 columns". Anything else stays as Python says it. */
export function shapeWords({ shape, type }: KernelVariable) {
  const size = /^\(?(\d+)(?:,\s*(\d+)?|\s*[x×]\s*(\d+))?\)?$/.exec(shape ?? '')
  if (!size) return shape ?? type
  const columns = size[2] ?? size[3]
  return columns
    ? `${counted(Number(size[1]), 'row')}, ${counted(Number(columns), 'column')}`
    : counted(Number(size[1]), 'value')
}

function Memory({ variables }: { variables: Array<KernelVariable> }) {
  return (
    <Part title="In memory">
      {variables.length ? (
        <Facts
          items={variables.map((variable) => [
            <Mono
              key={variable.name}
              className="block truncate"
              title={variable.preview ?? variable.type}
            >
              {variable.name}
            </Mono>,
            shapeWords(variable),
          ])}
        />
      ) : (
        <Said>
          Nothing yet. The answer of each cell is kept under its name.
        </Said>
      )}
    </Part>
  )
}

const outcomes: Record<string, string> = {
  ok: 'worked',
  running: 'is running',
  timeout: 'took too long',
  cancelled: 'was stopped',
}

function runFailure(run: NotebookRun, cells: ReadonlyArray<NotebookCell>) {
  if (run.message) return run.message
  const failed = run.cells.find(
    (cell) => !['ok', 'running'].includes(cell.status),
  )
  if (!failed) return null
  const name = cells.find((cell) => cell.id === failed.cell_id)?.name
  return `${name ?? 'A cell'}: ${failed.error ?? failed.status}`
}

function Schedule({
  schedule,
  runs,
  cells,
  can,
  dirty,
  onRun,
  onChange,
  projectZone,
}: {
  schedule: NotebookSchedule | null
  runs: NotebookRuns | null
  cells: ReadonlyArray<NotebookCell>
  can: { run: boolean; schedule: boolean }
  dirty: boolean
  onRun: () => void
  onChange: () => void
  /** The project's time zone, whose clock the schedule goes by. */
  projectZone: string
}) {
  const zone = useTimeZone()
  const items = runs?.items ?? []
  const said = !schedule
    ? 'Off. Turn it on to have fresh answers waiting every morning.'
    : !schedule.approved
      ? 'Paused, because the notebook changed. Set the time again to go on.'
      : !schedule.enabled
        ? 'Paused.'
        : `${describeCron(schedule.cron)}, ${projectZone} time.`
  return (
    <Part title="Run it by itself">
      <Said>{said}</Said>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" disabled={!can.schedule} onClick={onChange}>
          {schedule ? 'Change the time' : 'Choose a time'}
        </Button>
        <Button
          variant="outline"
          disabled={!can.run}
          title={
            dirty
              ? 'Runs the saved notebook, without your latest changes'
              : 'Runs all of it. You can close this page.'
          }
          onClick={onRun}
        >
          Run it now
        </Button>
      </div>
      {items.length ? (
        <ul
          aria-label="Its last runs"
          className="m-0 flex w-full list-none flex-col gap-1.5 p-0"
        >
          {items.slice(0, 4).map((run) => {
            const why = runFailure(run, cells)
            const bad = !['ok', 'running'].includes(run.status)
            return (
              <li key={run.id} className="flex min-w-0 items-start gap-2">
                <Dot
                  tone={bad ? 'bad' : run.status === 'ok' ? 'ok' : 'neutral'}
                  className="mt-1.5"
                />
                <span className="min-w-0 [overflow-wrap:anywhere] text-text-2">
                  {moment(run.started_at, zone, Date.now())}{' '}
                  {outcomes[run.status] ?? 'failed'}
                  {why ? `. ${why}` : ''}
                </span>
              </li>
            )
          })}
        </ul>
      ) : null}
    </Part>
  )
}

function outlineTone(
  id: string,
  states: Record<string, CellState>,
  stale: Map<string, string>,
) {
  if (stale.has(id)) return 'warn' as const
  const status = states[id]?.status
  if (status === 'ok') return 'ok' as const
  return status === 'error' ? ('bad' as const) : ('neutral' as const)
}

function Contents({
  cells,
  states,
  stale,
  selected,
  onSelect,
}: {
  cells: ReadonlyArray<NotebookCell>
  states: Record<string, CellState>
  stale: Map<string, string>
  selected: string | null
  onSelect: (id: string) => void
}) {
  const items = outline(cells)
  // A short notebook is its own list of contents.
  if (items.length < 7) return null
  return (
    <Fold title="What is in it">
      <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
        {items.map((item, index) => (
          <li key={`${item.id}-${index}`}>
            <Button
              variant="item"
              aria-current={selected === item.id}
              className="min-h-7 gap-2 py-0"
              onClick={() => {
                onSelect(item.id)
                document
                  .getElementById(`cell-${item.id}`)
                  ?.scrollIntoView({ block: 'start' })
              }}
            >
              {item.kind === 'cell' ? (
                <Dot tone={outlineTone(item.id, states, stale)} />
              ) : null}
              <span className="truncate">{item.text}</span>
            </Button>
          </li>
        ))}
      </ul>
    </Fold>
  )
}

export function NotebookSide({
  env,
  path,
  reads,
  variables,
  contents,
  schedule,
}: {
  env: string
  path: string
  reads: ReadonlyArray<string>
  variables: Array<KernelVariable>
  contents: React.ComponentProps<typeof Contents>
  schedule: React.ComponentProps<typeof Schedule>
}) {
  return (
    <SidePanel
      name="notebook"
      usual={290}
      from="xl"
      aria-label="About this notebook"
    >
      <Contents {...contents} />
      <Reads env={env} reads={reads} />
      <Memory variables={variables} />
      <Schedule {...schedule} />
      <Part title="Where it’s kept">
        <Mono className="[overflow-wrap:anywhere]">notebooks/{path}</Mono>
        <Said>
          An ordinary Jupyter file. Its SQL can read and change the tables that
          your role lets you.
        </Said>
      </Part>
    </SidePanel>
  )
}
