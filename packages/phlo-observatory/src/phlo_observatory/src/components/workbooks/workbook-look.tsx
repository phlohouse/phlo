/** What phlo reads in a workbook: a picture of it, what is wrong, and the rows of each table. */
import * as React from 'react'
import { cn } from '@/lib/utils'
import { counted } from '@/lib/words'
import { Button } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import { Block, ListPad } from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import { Segmented } from '@/components/ui/toggle-group'
import type { Column } from '@/components/ui/table'
import type {
  WorkbookLook,
  WorkbookProblem,
  WorkbookRows,
  WorkbookSheet,
} from '@/lib/data/api/workbooks'

/** What tells apart the places on a sheet: a wrong cell has the name of the range that it is in. */
const placeOf = (label: string, ref: string | null) => `${label}:${ref ?? ''}`

/** The name of the value or table that a place is in. */
export const markOf = (place: string) => place.slice(0, place.indexOf(':'))

const manyProblems = 20

/** Everything that is wrong with a workbook, to correct in Excel or in the layout. */
export function WorkbookProblems({
  problems,
  picked,
  onPick,
}: {
  problems: Array<WorkbookProblem>
  picked?: string
  /** Shows where it is on the picture. */
  onPick?: (place: string) => void
}) {
  const [all, setAll] = React.useState(false)
  return (
    <ul aria-label="What is wrong" className="m-0 list-none p-0">
      {(all ? problems : problems.slice(0, manyProblems)).map(
        ({ field, ref, message }) => {
          const says = (
            <span className="flex min-w-0 flex-wrap items-baseline gap-x-2 [overflow-wrap:anywhere]">
              {field ? <span className="font-medium">{field}</span> : null}
              {ref ? (
                <span className="font-mono text-[12px] text-text-3">{ref}</span>
              ) : null}
              <span className="text-bad-text">{message}</span>
            </span>
          )
          return (
            <li
              key={`${field}:${ref}:${message}`}
              className="border-b border-line-soft px-3 py-1 text-[13px] last:border-b-0"
            >
              {onPick && field ? (
                <Button
                  variant="bare"
                  size="none"
                  aria-pressed={picked === placeOf(field, ref)}
                  onClick={() => onPick(placeOf(field, ref))}
                >
                  {says}
                </Button>
              ) : (
                says
              )}
            </li>
          )
        },
      )}
      {!all && problems.length > manyProblems ? (
        <li className="px-3 py-1">
          <Button variant="outline" size="sm" onClick={() => setAll(true)}>
            Show all {problems.length}
          </Button>
        </li>
      ) : null}
    </ul>
  )
}

export const typeWords: Partial<Record<string, string>> = {
  str: 'Text',
  int: 'Whole number',
  float: 'Number',
  bool: 'Yes or no',
  date: 'Date',
  datetime: 'Date and time',
}

export const cellWords = (value: WorkbookRows['rows'][number][number]) =>
  typeof value === 'number'
    ? String(value)
    : typeof value === 'boolean'
      ? value
        ? 'yes'
        : 'no'
      : value

export function WorkbookTable({ table }: { table: WorkbookRows }) {
  type Row = WorkbookRows['rows'][number]
  const columns = table.columns.map(({ name, type }, index): Column<Row> => ({
    key: name,
    head: (
      <span
        className={cn(
          'flex flex-col pt-1 pb-0.5 leading-tight',
          ['int', 'float'].includes(type) && 'items-end',
        )}
      >
        <span className="font-mono text-foreground">{name}</span>
        <span className="text-[11.5px] font-normal">
          {typeWords[type] ?? type}
        </span>
      </span>
    ),
    kind: ['int', 'float'].includes(type) ? 'number' : 'text',
    cell: (row) =>
      cellWords(row[index] ?? null) ?? <span className="text-faint">–</span>,
  }))
  return (
    <Block
      flush
      title={<span className="font-mono">{table.table}</span>}
      aside={
        table.rows.length < table.row_count
          ? `First ${table.rows.length} of ${counted(table.row_count, 'row')}`
          : counted(table.row_count, 'row')
      }
    >
      <DataTable
        frameless
        label={`Rows for ${table.table}`}
        columns={columns}
        rows={table.rows}
        empty="This workbook has no rows for it."
      />
    </Block>
  )
}

const marked = (ranges: WorkbookSheet['ranges']) =>
  new Set(ranges.map(({ label }) => label)).size

const least = 0.35

/** The sheet as Excel shows it, with a frame around each value that phlo reads. */
function Sheet({
  sheet,
  picked,
  onPick,
}: {
  sheet: WorkbookSheet
  picked?: string
  onPick: (place: string) => void
}) {
  const frame = React.useRef<HTMLDivElement>(null)
  React.useEffect(() => {
    frame.current
      ?.querySelector('[aria-pressed=true]')
      ?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [picked, sheet])
  const part = (value: number, of: number) => `${(value / of) * 100}%`
  return (
    <div className="overflow-x-auto" ref={frame}>
      <div
        className="relative"
        style={{
          width: '100%',
          minWidth: sheet.width * least,
          maxWidth: sheet.width,
        }}
      >
        <img
          src={sheet.picture}
          width={sheet.width}
          height={sheet.height}
          alt={`The sheet ${sheet.name}, with ${counted(marked(sheet.ranges), 'marked place')}`}
          className="block h-auto w-full bg-white"
        />
        {sheet.ranges.map(({ label, ref, problem, ...area }) => (
          <Button
            key={placeOf(label, ref)}
            variant="bare"
            size="none"
            aria-pressed={picked === placeOf(label, ref)}
            aria-label={`${label}, ${ref}${problem ? `: ${problem}` : ''}`}
            title={`${label} · ${ref}${problem ? `\n${problem}` : ''}`}
            onClick={() => onPick(placeOf(label, ref))}
            className={cn(
              'absolute rounded-[2px]',
              picked === placeOf(label, ref) &&
                (problem
                  ? 'outline-3 outline-bad-text'
                  : 'outline-3 outline-primary'),
            )}
            style={{
              left: part(area.left, sheet.width),
              top: part(area.top, sheet.height),
              width: part(area.right - area.left, sheet.width),
              height: part(area.bottom - area.top, sheet.height),
            }}
          />
        ))}
      </div>
      {sheet.cut ? (
        <ListPad className="text-[12.5px] text-muted-foreground">
          The picture stops here. phlo reads the rest of the sheet too.
        </ListPad>
      ) : null}
    </div>
  )
}

export function WorkbookPicture({
  sheets,
  picked,
  onPick,
}: {
  sheets: Array<WorkbookSheet>
  picked?: string
  onPick: (place: string) => void
}) {
  const [chosen, setChosen] = React.useState<string>()
  // A place that someone picked shows the sheet that it is on.
  const [followed, setFollowed] = React.useState(picked)
  if (picked !== followed) {
    setFollowed(picked)
    const on = sheets.find(({ ranges }) =>
      ranges.some(({ label, ref }) => placeOf(label, ref) === picked),
    )
    if (on) setChosen(on.name)
  }
  const sheet =
    sheets.find(({ name }) => name === chosen) ??
    sheets.find(({ ranges }) => ranges.some(({ problem }) => problem)) ??
    sheets[0]
  if (!sheet) return null
  return (
    <>
      {sheets.length > 1 ? (
        <ListPad className="border-b border-line">
          <Segmented
            aria-label="Sheet"
            value={sheet.name}
            onValueChange={setChosen}
            options={sheets.map(({ name }) => ({ value: name, label: name }))}
          />
        </ListPad>
      ) : null}
      <Sheet key={sheet.name} sheet={sheet} picked={picked} onPick={onPick} />
    </>
  )
}

/** The picture, with what is wrong above it and the rows below. */
export function WorkbookLooked({ look }: { look: WorkbookLook }) {
  const [picked, setPicked] = React.useState<string>()
  const { problems, sheets, tables } = look
  const pick = (place: string) =>
    setPicked((now) => (now === place ? undefined : place))
  return (
    <>
      {problems.length ? (
        <Block
          flush
          title={`${counted(problems.length, 'thing')} to correct`}
          aside="It is not loaded until then"
        >
          <WorkbookProblems
            problems={problems}
            picked={picked}
            onPick={sheets.length ? pick : undefined}
          />
        </Block>
      ) : null}
      {sheets.length ? (
        <Block
          flush
          title="What phlo reads"
          aside={counted(
            sheets.reduce((all, { ranges }) => all + marked(ranges), 0),
            'place',
          )}
        >
          <WorkbookPicture sheets={sheets} picked={picked} onPick={pick} />
        </Block>
      ) : null}
      {tables.map((table) => (
        <WorkbookTable key={table.table} table={table} />
      ))}
      {!problems.length && !tables.length ? (
        <ListPad>
          <Said>This layout reads nothing from the workbook.</Said>
        </ListPad>
      ) : null}
    </>
  )
}
