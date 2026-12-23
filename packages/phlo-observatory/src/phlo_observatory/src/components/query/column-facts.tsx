/** What one column of a table holds, and what is built from the table. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { getTableMap } from '@/lib/data/api/tables'
import { columnQuestions, shown } from '@/lib/column-questions'
import { typeWords } from '@/lib/table-facts'
import { counted, number, tableName } from '@/lib/words'
import { useAnswer } from '@/components/query/use-answer'
import { Bars } from '@/components/ui/bars'
import { Facts } from '@/components/ui/facts'
import { Said } from '@/components/ui/notice'
import { Skeleton } from '@/components/ui/separator'
import {
  Block,
  ClosePane,
  Line,
  Lines,
  ListPad,
  PickHeader,
} from '@/components/ui/split'
import type { PickedColumn } from '@/components/tables/table-tree'
import type { TableMap } from '@/lib/data/api/tables'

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
  const ask = columnQuestions(column.table.sql, column.name, column.type)
  const facts = useAnswer(env, ask.facts)
  const values = useAnswer(env, ask.values)
  const row = facts?.result?.rows[0]
  const error = facts?.error ?? values?.error
  return (
    <>
      <PickHeader
        title={column.name}
        code
        onBack={onClose}
        actions={<ClosePane onClose={onClose} />}
      >
        {error ? typeWords(column.type) : columnWords(column.type, row)}
      </PickHeader>
      {error ? (
        <ListPad>
          <Said tone="bad">{error}</Said>
        </ListPad>
      ) : null}
      {facts ? null : (
        <ListPad>
          <Skeleton className="h-16 w-full" />
        </ListPad>
      )}
      {row?.smallest !== undefined ? (
        <Block title="From smallest to largest">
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
        </Block>
      ) : null}
      {values?.result?.rows.length ? (
        <Block title="What it holds the most">
          <Bars
            label={`What ${column.name} holds the most`}
            rows={values.result.rows}
            name="value"
            value="times"
          />
        </Block>
      ) : null}
      <UsedBy env={env} column={column} />
    </>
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
    <Block
      title={next.length ? `Built from ${column.table.name}` : 'The table'}
      aside={
        <Link
          to="/assets/$assetId"
          params={{ assetId: asset }}
          search={{ env }}
        >
          Open {sql}
        </Link>
      }
    >
      {next.length ? (
        <Lines label={`Built from ${column.table.name}`}>
          {next.slice(0, 5).map((table) => (
            <Line key={table.asset_id}>
              <Link
                to="/assets/$assetId"
                params={{ assetId: table.asset_id }}
                search={{ env }}
                className="font-mono text-[12.5px]"
              >
                {tableName(table.asset_id)}
              </Link>
            </Line>
          ))}
          {next.length > 5 ? (
            <Line>{counted(next.length - 5, 'more table', 'more tables')}</Line>
          ) : null}
        </Lines>
      ) : (
        <Said>Nothing is built from it yet.</Said>
      )}
    </Block>
  )
}
