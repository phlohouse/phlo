/** What one column of a table holds: its range, how its values spread, and how they moved. */
import {
  averageByDay,
  columnQuestions,
  dayOf,
  shown,
  spread,
} from '@/lib/column-questions'
import { checksOf, outcomeWords, typeWords } from '@/lib/table-facts'
import { counted, number } from '@/lib/words'
import { useAnswer } from '@/components/query/use-answer'
import { Dot } from '@/components/phlo/status'
import { Bars } from '@/components/ui/bars'
import { FactStrip } from '@/components/ui/facts'
import { ColumnBars, Trend } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Skeleton } from '@/components/ui/separator'
import {
  Block,
  BlockPair,
  Line,
  Lines,
  PickHeader,
} from '@/components/ui/split'
import type { ApiAssetDetail, AssetChecks } from '@/lib/data/api/assets'
import type { Fact } from '@/components/ui/facts'
import type { Env } from '@/lib/data/types'

type Column = ApiAssetDetail['columns'][number]
type Row = Record<string, unknown>

function facts(row: Row): Array<Fact> {
  const all = Number(row.all_rows)
  const share = all ? (100 * Number(row.filled)) / all : 0
  const filled: Fact = [
    'Filled in',
    all
      ? `${share.toLocaleString('en-GB', { maximumFractionDigits: 1 })}%`
      : 'No rows',
  ]
  const different: Array<Fact> =
    row.different === undefined
      ? []
      : [['Different values', number(Number(row.different))]]
  if (row.smallest === undefined)
    return [['Rows', number(all)], filled, ...different]
  return [
    ['Smallest', shown(row.smallest)],
    ...(row.average === undefined
      ? different
      : [['Average', shown(row.average)] as const]),
    ['Largest', shown(row.largest)],
    filled,
  ]
}

const sizes = (value: number) =>
  value.toLocaleString('en-GB', {
    notation: 'compact',
    maximumSignificantDigits: 3,
  })

/** Bars for a number: how many rows fall in each stretch between the smallest and the largest. */
function Spread({
  env,
  sql,
  column,
  row,
}: {
  env: Env
  sql: string
  column: Column
  row: Row
}) {
  const ask = spread(
    sql,
    column.name,
    Number(row.smallest),
    Number(row.largest),
  )
  const answer = useAnswer(env, ask?.sql ?? null)
  if (!ask) return <Said>Every row has the same value.</Said>
  if (!answer) return <Skeleton className="h-12 w-full" />
  if (!answer.result) return <Said tone="bad">{answer.error}</Said>
  const times = new Map(
    answer.result.rows.map((found) => [
      Number(found.place),
      Number(found.times),
    ]),
  )
  const from = (index: number) => ask.from + index * ask.width
  return (
    <ColumnBars
      label={`How the values of ${column.name} spread, from ${sizes(ask.from)} to ${sizes(from(ask.places))}`}
      className="h-16"
      bars={Array.from({ length: ask.places }, (_, index) => ({
        value: times.get(index) ?? 0,
        says: `${sizes(from(index))} to ${sizes(from(index + 1))}: ${counted(times.get(index) ?? 0, 'row')}`,
      }))}
      ticks={[0, 4, 8, 12].map((index) => ({
        at: index / ask.places,
        label: sizes(from(index)),
      }))}
    />
  )
}

/** One value for each of the last days that have any. */
function ByDay({
  env,
  question,
  label,
  line,
}: {
  env: Env
  question: string
  label: string
  /** An average moves, so it is a line. A count of rows is a bar. */
  line: boolean
}) {
  const answer = useAnswer(env, question)
  if (!answer) return <Skeleton className="h-12 w-full" />
  if (!answer.result) return <Said tone="bad">{answer.error}</Said>
  const days = answer.result.rows.toReversed()
  const [first, last] = [days[0], days.at(-1)]
  if (!first || !last) return <Said>There are no days to show.</Said>
  const values = days.map((found) => Number(found.value))
  const ticks = [
    { at: 0, label: shown(first.day) },
    ...(days.length > 1 ? [{ at: 1, label: shown(last.day) }] : []),
  ]
  // A line cannot go below its bottom, so amounts below nothing are bars from their lowest.
  return line && Math.min(...values) >= 0 ? (
    <Trend label={label} points={values} ticks={ticks} />
  ) : (
    <ColumnBars
      label={label}
      className="h-16"
      bars={days.map((found, index) => ({
        value: Math.max(0, values[index] ?? 0),
        says: `${shown(found.day)}: ${shown(found.value)}`,
      }))}
      ticks={ticks}
    />
  )
}

function Drawings({
  env,
  sql,
  asset,
  column,
  row,
}: {
  env: Env
  sql: string
  asset: ApiAssetDetail
  column: Column
  row: Row
}) {
  if (!Number(row.filled)) return null
  const dated = dayOf(asset.columns, column)
  const averaged = row.average !== undefined
  if (!averaged && !dated) return null
  const days = dated
    ? averageByDay(sql, dated, averaged ? column.name : null)
    : null
  const byDay = days ? (
    <Block
      title={averaged ? `Average by day of ${dated}` : 'Rows by day'}
      aside="The last 24 days with rows"
    >
      <ByDay
        env={env}
        question={days}
        line={averaged}
        label={
          averaged
            ? `Average ${column.name} by day`
            : `Rows by day of ${column.name}`
        }
      />
    </Block>
  ) : null
  if (!averaged) return byDay
  const spreads = (
    <Block title="How the values spread">
      <Spread env={env} sql={sql} column={column} row={row} />
    </Block>
  )
  return byDay ? (
    <BlockPair>
      {spreads}
      {byDay}
    </BlockPair>
  ) : (
    spreads
  )
}

const mentions = (text: string, column: string) =>
  text
    .toLowerCase()
    .split(/[^\p{L}\p{N}_]+/u)
    .includes(column.toLowerCase()) ||
  text.toLowerCase().endsWith(`_${column.toLowerCase()}`)

/** The checks that name the column. */
function Rules({
  checks,
  column,
}: {
  checks: AssetChecks | null
  column: string
}) {
  const rules = checks
    ? checksOf(checks).filter(
        ({ name, words }) => mentions(name, column) || mentions(words, column),
      )
    : []
  if (!rules.length) return null
  return (
    <Block title="Checks on this column">
      <Lines label="Checks on this column">
        {rules.map((check) => (
          <Line
            key={check.name}
            mark={<Dot tone={outcomeWords[check.outcome].tone} />}
            aside={outcomeWords[check.outcome].words}
          >
            {check.words}
          </Line>
        ))}
      </Lines>
    </Block>
  )
}

export function ColumnProfile({
  env,
  asset,
  sql,
  column,
  checks,
  previous,
  next,
  onBack,
  actions,
}: {
  env: Env
  asset: ApiAssetDetail
  /** The table's name in a query. */
  sql: string
  column: Column
  checks: AssetChecks | null
  previous?: () => void
  next?: () => void
  onBack: () => void
  actions?: React.ReactNode
}) {
  const ask = columnQuestions(sql, column.name, column.type)
  const answer = useAnswer(env, ask.facts)
  const values = useAnswer(env, ask.values)
  const row = answer?.result?.rows[0]
  const error = answer?.error ?? values?.error
  return (
    <>
      <PickHeader
        title={column.name}
        code
        previous={previous}
        next={next}
        onBack={onBack}
        actions={actions}
      >
        {typeWords(column.type)}
        {column.type ? ` (${column.type})` : ''}.{' '}
        {column.description ?? 'Nobody has said what it is yet.'}
      </PickHeader>
      <Said tone="bad" className="px-3 py-2">
        {error}
      </Said>
      {row ? (
        <FactStrip items={facts(row)} />
      ) : error ? null : (
        <div className="px-3 py-2" role="status" aria-label="Loading">
          <Skeleton className="h-9 w-full" />
        </div>
      )}
      {row ? (
        <Drawings env={env} sql={sql} asset={asset} column={column} row={row} />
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
      <Rules checks={checks} column={column.name} />
    </>
  )
}
