/** The tables that one reason keeps from loading, with what people see in them meanwhile. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { moment } from '@/lib/time'
import { cn } from '@/lib/utils'
import { number, tableName } from '@/lib/words'
import { useDomains } from '@/components/phlo/domain'
import { KindMark } from '@/components/phlo/status'
import { Button } from '@/components/ui/button'
import { DataTable, rowLinkClass } from '@/components/ui/table'
import type { Column } from '@/components/ui/table'
import type { ReasonDetail } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'

type HeldTable = ReasonDetail['tables'][number]

const showsFrom = (table: HeldTable, zone: string, now: string) => {
  const file = table.kind === 'file'
  if (table.state === 'recovered')
    return file ? 'Written since' : 'Loaded since'
  if (table.state === 'retrying') return file ? 'Being written' : 'Loading now'
  return table.last_worked_at
    ? moment(table.last_worked_at, zone, now)
    : file
      ? 'Never written'
      : 'Never loaded'
}

export function HeldTables({
  env,
  tables,
  first,
  zone,
  now,
}: {
  env: Env
  tables: ReasonDetail['tables']
  /** How many to show before someone asks for all of them. */
  first: number
  zone: string
  now: string
}) {
  const [all, setAll] = React.useState(false)
  const { groups } = useDomains(tables, ({ domain }) => domain, {
    noun: tables.some(({ kind }) => kind === 'file') ? 'item' : 'table',
    first: all ? undefined : first,
  })
  const columns: Array<Column<HeldTable>> = [
    {
      key: 'table',
      head: 'Table',
      title: (table) => table.asset_id,
      cell: (table) => (
        <span className="flex min-w-0 items-center gap-2">
          <KindMark kind={table.kind} layer={table.layer} />
          <Link
            to="/assets/$assetId"
            params={{ assetId: table.asset_id }}
            search={{ env }}
            className={cn(rowLinkClass, 'truncate font-mono text-[12.5px]')}
          >
            {tableName(table.asset_id)}
          </Link>
        </span>
      ),
    },
    {
      key: 'from',
      head: 'Shows data from',
      width: '120px',
      className: (table) => table.state === 'recovered' && 'text-ok-text',
      cell: (table) => showsFrom(table, zone, now),
    },
    {
      key: 'used',
      head: 'Used, 7 d',
      hint: 'Times it was queried or opened here in the last 7 days',
      width: '72px',
      kind: 'number',
      phone: 'hide',
      cell: (table) => (table.kind === 'file' ? '' : number(table.uses)),
    },
  ]
  const byDay = tables.some(({ missing }) => missing.length)
  if (byDay)
    columns.splice(3, 0, {
      key: 'missing',
      head: 'Still missing',
      width: '148px',
      title: (table) =>
        table.missing.map(({ partition }) => partition).join(', ') || undefined,
      cell: ({ missing }) =>
        missing.length > 1
          ? `${missing[0].partition} and ${number(missing.length - 1)} more`
          : (missing[0]?.partition ?? ''),
    })
  // There is no room for both.
  if (!byDay && tables.some(({ description }) => description))
    columns.push({
      key: 'about',
      head: 'What it is',
      phone: 'hide',
      className: 'text-text-3',
      title: (table) => table.description ?? undefined,
      cell: (table) => table.description ?? '',
    })
  return (
    <DataTable
      label="What it holds up"
      frameless
      stacks
      groups={groups}
      rowKey={(table) => table.asset_id}
      columns={columns}
      footer={
        tables.length > first ? (
          <Button variant="link" onClick={() => setAll((before) => !before)}>
            {all ? 'Show fewer' : `Show all ${number(tables.length)}`}
          </Button>
        ) : null
      }
    />
  )
}
