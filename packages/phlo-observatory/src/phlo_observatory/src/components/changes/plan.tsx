/** Before a change goes live: every table that changes, what people notice, and what stays as it was. */
import * as React from 'react'
import { ArrowRightIcon } from 'lucide-react'
import {
  furtherTables,
  modelWhy,
  ownTable,
  tableOf,
  tableWords,
  triedFor,
} from '@/lib/changes'
import { getFilesFrom } from '@/lib/data/api/after-live'
import { useTimeZone, whenWords } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { counted, number } from '@/lib/words'
import { CommandLine } from '@/components/activity/command-line'
import { BeforeAfter } from '@/components/changes/before-after'
import { Files } from '@/components/changes/panes'
import { Button } from '@/components/ui/button'
import { Notice } from '@/components/ui/notice'
import { Block, PickHeader } from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import type { FileFrom } from '@/lib/data/api/after-live'
import type { Change, ChangeTry, TriedTable } from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'

const shownRows = 25

type Planned = {
  key: string
  what: string
  how: string
  table?: TriedTable
  effect: string
}

function rowsOf(change: Change, run: ChangeTry | null): Array<Planned> {
  const order = (run?.assets ?? []).map(({ key }) => tableOf(key))
  const at = (name: string) => {
    const place = order.indexOf(tableOf(name))
    return place < 0 ? order.length : place
  }
  return [
    ...change.models.map((item) => {
      const table = ownTable(item.model, run)
      return {
        key: item.model,
        what: tableOf(item.model),
        how: !item.builds ? 'New words' : item.new ? 'New table' : 'New SQL',
        table,
        effect: !item.builds
          ? 'No table is built for it. Pages show it straight away.'
          : item.new
            ? modelWhy(change, item.model) || 'Nobody reads it yet.'
            : table
              ? `${tableWords(table)}.`
              : 'Nobody has tried it, so phlo can’t say.',
      }
    }),
    ...furtherTables(change, run)
      .filter((table) => !table.same)
      .map((table) => ({
        key: table.table,
        what: tableOf(table.table),
        how: 'Built again',
        table,
        effect: `${tableWords(table)}.`,
      })),
  ].sort((a, b) => at(a.what) - at(b.what))
}

const Becomes = ({ table }: { table?: TriedTable }) =>
  table ? (
    <span className="inline-flex items-center gap-1.5">
      <span className="text-muted-foreground">
        {table.rows_before === null ? 'none' : number(table.rows_before)}
      </span>
      <ArrowRightIcon
        aria-label="becomes"
        className="size-3 shrink-0 text-faint"
      />
      <span>{counted(table.rows_after ?? 0, 'row')}</span>
    </span>
  ) : (
    <span className="text-faint">not known</span>
  )

/** Exported files are neither tried nor written again with a change. */
function fileWords(files: Array<FileFrom>, zone: string) {
  return files
    .map(
      ({ id, next_at: next }) =>
        `The file ${tableOf(id)} keeps its old rows until its next run${next ? ` ${whenWords(next, zone, Date.now())}` : ''}.`,
    )
    .join(' ')
}

/** "Built once, in this order, in about 3 seconds." */
function buildWords(tables: number, run: ChangeTry | null) {
  const seconds = run ? triedFor(run) : 0
  const about = counted(Math.max(1, Math.round(seconds)), 'second')
  return `Built once${tables > 1 ? ', in this order' : ''}${seconds ? `, in about ${about}` : ''}. `
}

/** What to know before it goes live. */
function Warnings({ change, run }: { change: Change; run: ChangeTry | null }) {
  const gone = (run?.tables ?? []).flatMap((each) =>
    [...each.columns_removed, ...Object.keys(each.columns_retyped)].map(
      (column) => `${tableOf(each.table)}.${column}`,
    ),
  )
  return (
    <>
      {change.builds && !run ? (
        <Notice strip tone="warn">
          Nobody has tried {change.models.length > 1 ? 'these' : 'this'} on a
          private copy, so the numbers aren’t known.
        </Notice>
      ) : null}
      {gone.length ? (
        <Notice strip tone="warn">
          Columns go or change type: {gone.join(', ')}. Whatever reads them can
          break.
        </Notice>
      ) : null}
    </>
  )
}

/** The tables that the list leaves out. */
const footer = (more: number, same: number, onMore: () => void) =>
  same || more ? (
    <>
      {more ? (
        <Button variant="link" onClick={onMore}>
          Show {counted(more, 'more', 'more')}
        </Button>
      ) : null}
      {same ? (
        <span>
          {counted(same, 'other table')}{' '}
          {same === 1 ? 'is built again and stays' : 'are built again and stay'}{' '}
          exactly the same.
        </span>
      ) : null}
    </>
  ) : undefined

export function Plan({
  env,
  change,
  run: tried,
  onGo,
  onBack,
}: {
  env: Env
  change: Change
  run: ChangeTry | null
  /** Puts it live, or null while that cannot be done. */
  onGo: (() => void) | null
  onBack: () => void
}) {
  const zone = useTimeZone()
  const [all, setAll] = React.useState(false)
  const run = tried?.current ? tried : null
  const several = change.models.length > 1
  const changed = change.models.flatMap(({ model, builds, new: isNew }) =>
    builds && !isNew ? model : [],
  )
  const files =
    useRead(
      ['files-from', env, ...changed],
      () => getFilesFrom({ data: { env, models: changed } }),
      changed.length > 0,
    ).value ?? []
  const rows = rowsOf(change, run)
  const shown = all ? rows : rows.slice(0, shownRows)
  const same = furtherTables(change, run).filter((table) => table.same).length
  const table = changed
    .map((model) => ownTable(model, run))
    .find((each) => each && !each.same)
  return (
    <>
      <PickHeader title="This is what goes live" onBack={onBack}>
        {change.builds ? buildWords(rows.length, run) : ''}
        {several
          ? 'You can undo all of it, or one of them.'
          : 'You can undo it.'}
      </PickHeader>
      <Warnings change={change} run={run} />
      <DataTable
        label="What goes live"
        frameless
        stacks
        rows={shown}
        rowKey={(row) => row.key}
        columns={[
          {
            key: 'what',
            head: 'What',
            kind: 'code',
            width: '210px',
            heads: true,
            title: (row) => row.what,
            cell: (row) => row.what,
          },
          { key: 'how', head: 'How', width: '96px', cell: (row) => row.how },
          ...(change.builds
            ? [
                {
                  key: 'after',
                  head: 'Now, and after',
                  width: '160px',
                  cell: (row: Planned) => <Becomes table={row.table} />,
                },
              ]
            : []),
          {
            key: 'effect',
            head: 'What people notice',
            wrap: true,
            phone: 'line',
            cell: (row) => row.effect,
          },
        ]}
        footer={footer(rows.length - shown.length, same, () => setAll(true))}
      />
      {change.builds ? null : <Files files={change.contents} />}
      {run && table ? (
        <BeforeAfter
          env={env}
          change={change.id}
          name={run.name}
          table={table}
        />
      ) : null}
      <Block title="What stays the same">
        Every other table, what was loaded, and every schedule.{' '}
        {changed.length
          ? 'What the SQL says now is kept, so it can come back. '
          : ''}
        {fileWords(files, zone)}
      </Block>
      <Block title="From a terminal">
        <CommandLine command={`phlo change live ${change.id}`} onRun={onGo} />
      </Block>
    </>
  )
}
