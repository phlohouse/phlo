/** What one column of a table holds, and what is built from the table. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { XIcon } from 'lucide-react'
import { getTableMap } from '@/lib/data/api/tables'
import { dateWords } from '@/lib/file-tables'
import { inSql, isNumber, typeWords } from '@/lib/table-facts'
import { counted, number, tableName } from '@/lib/words'
import { useAnswer } from '@/components/query/use-answer'
import { Bars } from '@/components/ui/bars'
import { Button, buttonVariants } from '@/components/ui/button'
import { Facts } from '@/components/ui/facts'
import { Heading } from '@/components/ui/heading'
import { Said } from '@/components/ui/notice'
import { Skeleton } from '@/components/ui/separator'
import { SidePanel } from '@/components/ui/side'
import type { PickedColumn } from '@/components/tables/table-tree'
import type { TableMap } from '@/lib/data/api/tables'

const most = 8

/** Questions about one column. Lists and nested values can only be counted. */
export function columnQuestions({ table, name, type }: PickedColumn) {
  const column = inSql(name.replaceAll('.', '\u0000')).replaceAll('\u0000', '.')
  const kind = typeWords(type)
  const plain = !['List', 'Several values', 'Not known'].includes(kind)
  const ordered = isNumber(type) || kind.startsWith('Date')
  const facts = [
    'count(*) as all_rows',
    `count(${column}) as filled`,
    ...(plain ? [`count(distinct ${column}) as different`] : []),
    ...(ordered
      ? [`min(${column}) as smallest`, `max(${column}) as largest`]
      : []),
    ...(isNumber(type) ? [`avg(cast(${column} as double)) as average`] : []),
  ]
  return {
    facts: `select ${facts.join(', ')}\nfrom ${table.sql}`,
    values:
      plain && !ordered
        ? `select ${column} as value, count(*) as times\nfrom ${table.sql}\ngroup by 1\norder by 2 desc, 1\nlimit ${most}`
        : null,
  }
}

const shown = (value: unknown) =>
  value === null || value === undefined
    ? 'None'
    : typeof value === 'number' || !Number.isNaN(Number(value))
      ? Number(value).toLocaleString('en-GB', { maximumFractionDigits: 2 })
      : dateWords(String(value))

/** "Text. 3 different values, never empty." */
export function columnWords(
  type: string,
  row: Record<string, unknown> | undefined,
) {
  if (!row) return `${typeWords(type)}.`
  const all = Number(row.all_rows)
  const empty = all - Number(row.filled)
  if (!all) return `${typeWords(type)}. The table has no rows.`
  const different =
    row.different === undefined
      ? ''
      : `${counted(Number(row.different), 'different value')}, `
  const gaps = empty
    ? empty === all
      ? 'always empty'
      : `empty in ${number(empty)} of ${counted(all, 'row')}`
    : 'never empty'
  const words = `${different}${gaps}`
  return `${typeWords(type)}. ${words.charAt(0).toUpperCase()}${words.slice(1)}.`
}

export function ColumnFacts({
  env,
  column,
  onClose,
}: {
  env: string
  column: PickedColumn
  onClose: () => void
}) {
  const ask = columnQuestions(column)
  const facts = useAnswer(env, ask.facts)
  const values = useAnswer(env, ask.values)
  const row = facts?.result?.rows[0]
  const error = facts?.error ?? values?.error
  return (
    <SidePanel
      aria-label={`About ${column.name}`}
      aria-busy={!facts}
      from="xl"
      className="xl:w-[290px]"
    >
      <div className="flex flex-col gap-3">
        <div className="flex items-start gap-2">
          <Heading level={2} code className="flex-1 pt-0.5">
            {column.name}
          </Heading>
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label={`Close ${column.name}`}
            onClick={onClose}
          >
            <XIcon />
          </Button>
        </div>
        <Said>
          {error ? typeWords(column.type) : columnWords(column.type, row)}
        </Said>
        <Said tone="bad">{error}</Said>
        {facts ? null : <Skeleton className="h-16 w-full" />}
        {row?.smallest !== undefined ? (
          <Facts
            keyWidth={80}
            items={[
              ['Smallest', shown(row.smallest)],
              ['Largest', shown(row.largest)],
              ...(row.average === undefined
                ? []
                : [['Average', shown(row.average)] as const]),
            ]}
          />
        ) : null}
        {values?.result?.rows.length ? (
          <Bars
            label={`What ${column.name} holds the most`}
            rows={values.result.rows}
            name="value"
            value="times"
          />
        ) : null}
      </div>
      <UsedBy env={env} column={column} />
    </SidePanel>
  )
}

function UsedBy({ env, column }: { env: string; column: PickedColumn }) {
  const { asset, sql } = column.table
  const [map, setMap] = React.useState<TableMap | null>(null)
  React.useEffect(() => {
    setMap(null)
    if (!asset) return
    let wanted = true
    getTableMap({ data: { env, table: asset } }).then(
      (read) => wanted && setMap(read),
      // The column is still explained without it.
      () => undefined,
    )
    return () => {
      wanted = false
    }
  }, [env, asset])
  if (!asset) return null
  const next = map?.direct.tables ?? []
  return (
    <div className="flex flex-col items-start gap-2.5">
      <Heading level={2}>
        {next.length ? `Built from ${column.table.name}` : 'The table'}
      </Heading>
      {next.slice(0, 5).map((table) => (
        <Link
          key={table.asset_id}
          to="/assets/$assetId"
          params={{ assetId: table.asset_id }}
          search={{ env }}
          className="font-mono text-[12.5px] [overflow-wrap:anywhere]"
        >
          {tableName(table.asset_id)}
        </Link>
      ))}
      {next.length > 5 ? (
        <Said>{counted(next.length - 5, 'more table', 'more tables')}</Said>
      ) : null}
      <Link
        to="/assets/$assetId"
        params={{ assetId: asset }}
        search={{ env }}
        className={buttonVariants({ variant: 'outline' })}
      >
        Open {sql}
      </Link>
    </div>
  )
}
