/** One row of an answer: all of its values, where it sits among the others, and its table. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import {
  alike,
  amounts,
  columnSpread,
  placeAmong,
  tableOf,
} from '@/lib/answer-rows'
import { getAssetChecks } from '@/lib/data/api/assets'
import { getTableAbout } from '@/lib/data/api/tables'
import {
  cellText,
  checksOf,
  freshness,
  isNumber,
  rightness,
  typeWords,
} from '@/lib/table-facts'
import { useTimeZone } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { cn } from '@/lib/utils'
import { counted, number } from '@/lib/words'
import { LateAfterOf } from '@/components/assets/late-after'
import { OwnerOf } from '@/components/assets/table-owner'
import { toneText } from '@/components/phlo/status'
import { Facts } from '@/components/ui/facts'
import { ColumnBars } from '@/components/ui/marks'
import { Ready } from '@/components/ui/ready'
import { Select } from '@/components/ui/select'
import { Block, ClosePane, ListPad, PickHeader } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import type { Column } from '@/components/ui/table'
import type { Fact as TableFact } from '@/lib/table-facts'
import type { PickTable } from '@/lib/pick-tables'
import type { QueryResult } from '@/lib/data/api/query'
import type { Env } from '@/lib/data/types'

type RowPaneProps = {
  env: Env
  result: QueryResult
  /** The question that brought the row. */
  sql: string
  tables: Array<PickTable>
  at: number
  onPick: (at: number | null) => void
}

const Empty = () => <span className="text-faint">empty</span>
const Value = ({ value }: { value: unknown }) =>
  value === null || value === undefined ? <Empty /> : cellText(value)

export function RowPane(props: RowPaneProps) {
  const { result, sql, tables, at, onPick, env } = props
  const row = result.rows[at]
  const table = React.useMemo(() => tableOf(sql, tables), [sql, tables])
  if (!row) return null
  const [first] = result.columns
  const last = result.rows.length - 1
  return (
    <>
      <PickHeader
        title={(first && cellText(row[first.name])) || `Row ${number(at + 1)}`}
        previous={at > 0 ? () => onPick(at - 1) : undefined}
        next={at < last ? () => onPick(at + 1) : undefined}
        onBack={() => onPick(null)}
        actions={<ClosePane onClose={() => onPick(null)} />}
      >
        Row {number(at + 1)} of {number(result.rows.length)}
        {table ? `, from ${table.sql}` : ''}
      </PickHeader>
      <Tabs defaultValue="row" className="shrink-0">
        <TabsList aria-label="Ways to look at the row">
          <TabsTrigger value="row">Row</TabsTrigger>
          <TabsTrigger value="columns">Columns</TabsTrigger>
          <TabsTrigger value="json">As JSON</TabsTrigger>
        </TabsList>
        <TabsContent value="row">
          <ListPad className="border-b border-line">
            <Facts
              keyWidth={112}
              items={result.columns.map(({ name }) => [
                <span
                  key="name"
                  title={name}
                  className="block truncate font-mono text-[12.5px]"
                >
                  {name}
                </span>,
                <span key="value" className="font-mono text-[12.5px]">
                  <Value value={row[name]} />
                </span>,
              ])}
            />
          </ListPad>
          <Alike {...props} />
          <Among result={result} at={at} />
          {table ? <About env={env} table={table} /> : null}
        </TabsContent>
        <TabsContent value="columns">
          <Columns result={result} />
        </TabsContent>
        <TabsContent value="json">
          <pre className="m-0 px-3 py-2 font-mono text-[12.5px] leading-normal [overflow-wrap:anywhere] whitespace-pre-wrap">
            {JSON.stringify(row, null, 2)}
          </pre>
        </TabsContent>
      </Tabs>
    </>
  )
}

const shownAlike = 5

function Alike({ result, at, onPick }: RowPaneProps) {
  const same = React.useMemo(() => alike(result, at), [result, at])
  if (!same) return null
  // The columns that differ say what sets the rows apart.
  const columns = result.columns
    .filter(({ name }) => name !== same.name)
    .slice(0, 3)
  return (
    <Block
      title={
        <>
          Same <span className="font-mono text-[12.5px]">{same.name}</span>,{' '}
          {same.value}
        </>
      }
      aside={counted(same.at.length, 'row')}
      flush
    >
      <DataTable
        label={`Rows with the same ${same.name}`}
        frameless
        rows={same.at.slice(0, shownAlike)}
        rowKey={(index) => index}
        isSelected={(index) => index === at}
        columns={columns.map(({ name, type }, place): Column<number> => ({
          key: name,
          head: name,
          kind: isNumber(type) ? 'number' : 'text',
          width: place ? '86px' : undefined,
          title: (index) => cellText(result.rows[index]?.[name]),
          cell: (index) => {
            const value = <Value value={result.rows[index]?.[name]} />
            return place ? (
              value
            ) : (
              <RowButton onClick={() => onPick(index)}>{value}</RowButton>
            )
          },
        }))}
      />
    </Block>
  )
}

const short = (value: number) =>
  value.toLocaleString('en-GB', {
    notation: 'compact',
    maximumSignificantDigits: 3,
  })

/** Bars for one number of the answer. The one that holds this row stands out. */
function Among({ result, at }: { result: QueryResult; at: number }) {
  const names = React.useMemo(() => amounts(result), [result])
  const [chosen, setChosen] = React.useState<string>()
  const name = chosen && names.includes(chosen) ? chosen : names[0]
  if (!name) return null
  const place = placeAmong(result, name, at)
  if (!place) return null
  const { times, edge } = place
  return (
    <Block
      title={
        <>
          Where <span className="font-mono text-[12.5px]">{name}</span> sits
          among the {number(result.rows.length)}
        </>
      }
      aside={
        names.length > 1 ? (
          <Select
            aria-label="Which number to compare"
            className="w-[108px]"
            value={name}
            onValueChange={setChosen}
            options={names.map((each) => ({ value: each, label: each }))}
          />
        ) : null
      }
    >
      <ColumnBars
        label={`How ${name} spreads over the rows of this answer`}
        picked={place.at}
        bars={times.map((count, index) => ({
          value: count,
          says: `${short(edge(index))} to ${short(edge(index + 1))}: ${counted(count, 'row')}${index === place.at ? ', this one among them' : ''}`,
        }))}
        ticks={[0, 3, 6, 9].map((index) => ({
          at: index / times.length,
          label: short(edge(index)),
        }))}
      />
    </Block>
  )
}

const FactWords = ({ fact }: { fact: TableFact }) => (
  <span
    className={cn(fact.tone !== 'ok' && toneText[fact.tone])}
    title={fact.more}
  >
    {fact.words}
  </span>
)

function About({
  env,
  table: { asset, sql },
}: {
  env: Env
  table: PickTable & { asset: string }
}) {
  const zone = useTimeZone()
  const about = useRead(['about', env, asset], () =>
    getTableAbout({ data: { env, table: asset } }),
  )
  const checks = useRead(['checks', env, asset], () =>
    getAssetChecks({ data: { id: asset, env } }),
  )
  return (
    <Block
      title="About this table"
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
      <Ready read={about} lines={4}>
        {(value) => {
          const now = value.observed_at
          return (
            <Facts
              keyWidth={100}
              items={[
                [
                  'Up to date?',
                  <React.Fragment key="fresh">
                    <FactWords fact={freshness(value, zone, now)} />{' '}
                    <LateAfterOf env={env} about={value} />
                  </React.Fragment>,
                ],
                [
                  'Right?',
                  checks.value ? (
                    <FactWords
                      key="right"
                      fact={rightness(checksOf(checks.value), zone, now)}
                    />
                  ) : checks.pending ? (
                    '…'
                  ) : (
                    'Not known'
                  ),
                ],
                ['Domain', value.table.domain],
                ['Owner', <OwnerOf key="owner" env={env} about={value} />],
                ['Used, 7 d', counted(value.table.uses, 'time')],
              ]}
            />
          )
        }}
      </Ready>
    </Block>
  )
}

/** What each column holds in this answer. */
function Columns({ result }: { result: QueryResult }) {
  const spreads = React.useMemo(
    () =>
      new Map(
        result.columns.map(({ name }) => [name, columnSpread(result, name)]),
      ),
    [result],
  )
  const columns: Array<Column<QueryResult['columns'][number]>> = [
    {
      key: 'name',
      head: 'Name',
      kind: 'code',
      title: ({ name }) => name,
      cell: ({ name }) => name,
    },
    {
      key: 'type',
      head: 'What it holds',
      width: '104px',
      className: 'text-text-3',
      title: ({ type }) => type ?? undefined,
      cell: ({ type }) => typeWords(type),
    },
    {
      key: 'different',
      head: 'Different',
      hint: 'Different values in this answer',
      width: '72px',
      kind: 'number',
      cell: ({ name }) => number(spreads.get(name)?.different ?? 0),
    },
    {
      key: 'empty',
      head: 'Empty',
      width: '58px',
      kind: 'number',
      cell: ({ name }) => number(spreads.get(name)?.empty ?? 0),
    },
  ]
  return (
    <DataTable
      label="Columns of this answer"
      frameless
      rows={result.columns}
      rowKey={({ name }) => name}
      columns={columns}
    />
  )
}
