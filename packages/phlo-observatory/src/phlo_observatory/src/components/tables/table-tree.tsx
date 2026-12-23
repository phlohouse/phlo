/** Every table someone can read, by team, with its columns. For the pages that ask questions. */
import * as React from 'react'
import {
  ChevronDownIcon,
  ChevronRightIcon,
  InfoIcon,
  TableIcon,
} from 'lucide-react'
import { getCatalogObjects, searchCatalog } from '@/lib/data/api/catalog'
import { groupTables, nearTables } from '@/lib/pick-tables'
import { remember, useRemembered } from '@/lib/remembered'
import { isBookkeeping, typeWords } from '@/lib/table-facts'
import { counted, errorWords, number } from '@/lib/words'
import { TableDetailsDialog } from '@/components/tables/table-details'
import { Button } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'
import { SearchInput } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import type { PickTable } from '@/lib/pick-tables'
import type { CatalogHit, CatalogObject } from '@/lib/data/api/catalog'

const key = (env: string) => `phlo:picked-tables:${env}`
const parse = (stored: unknown) =>
  Array.isArray(stored)
    ? stored.filter((item): item is string => typeof item === 'string')
    : []

export type PickedColumn = { table: PickTable; name: string; type: string }
type Act = {
  /** What a table is picked for, such as "Look at its rows". */
  label: string
  /** Why it can't be done now. */
  blocked?: string
  run: (table: PickTable) => void
}

const shownColumns = 12

function useColumns(env: string, table: PickTable) {
  const [columns, setColumns] = React.useState<Array<CatalogObject> | null>(
    null,
  )
  const [error, setError] = React.useState<string | null>(null)
  React.useEffect(() => {
    let wanted = true
    getCatalogObjects({
      data: { env, schema: table.schema, table: table.name },
    }).then(
      (read) => {
        if (!wanted) return
        if (read.state === 'available') setColumns(read.page.items)
        else setError(read.message)
      },
      (reason) => wanted && setError(errorWords(reason)),
    )
    return () => {
      wanted = false
    }
  }, [env, table.schema, table.name])
  return { columns, error }
}

function Columns({
  env,
  table,
  act,
  picked,
  onColumn,
}: {
  env: string
  table: PickTable
  act: Act
  picked?: PickedColumn | null
  onColumn?: (column: PickedColumn) => void
}) {
  const { columns, error } = useColumns(env, table)
  const [all, setAll] = React.useState(false)
  if (error)
    return (
      <Said tone="bad" className="py-1 pr-2 pl-7">
        {error}
      </Said>
    )
  if (!columns)
    return <Said className="py-1 pl-7 text-[12.5px]">Reading its columns…</Said>
  // The columns that phlo adds for itself come last.
  const own = columns.filter((column) => !isBookkeeping(column))
  const kept = columns.filter(isBookkeeping)
  const shown = all ? [...own, ...kept] : own.slice(0, shownColumns)
  const rest = columns.length - shown.length
  return (
    <ul aria-label={`Columns of ${table.sql}`} className="m-0 list-none p-0">
      {act.blocked === undefined ? (
        <li>
          <Button
            variant="link"
            onClick={() => act.run(table)}
            className="h-7 pl-7"
          >
            {act.label}
          </Button>
        </li>
      ) : null}
      {shown.map(({ name, data_type: type }) => (
        <li key={name}>
          <Button
            variant="item"
            aria-pressed={
              picked?.table.sql === table.sql && picked.name === name
            }
            disabled={!onColumn}
            title={`${name}, ${type ?? 'type not known'}`}
            onClick={() => onColumn?.({ table, name, type: type ?? '' })}
            className="min-h-7 gap-2 py-0 pl-7 data-[disabled]:opacity-100"
          >
            <span className="min-w-0 flex-1 truncate font-mono text-[12.5px]">
              {name}
            </span>
            <span className="shrink-0 text-[11.5px] text-muted-foreground">
              {typeWords(type)}
            </span>
          </Button>
        </li>
      ))}
      {rest > 0 ? (
        <li>
          <Button
            variant="link"
            onClick={() => setAll(true)}
            className="h-7 pl-7"
          >
            {counted(rest, 'more column', 'more columns')}
          </Button>
        </li>
      ) : null}
    </ul>
  )
}

type TableProps = {
  env: string
  table: PickTable
  open: boolean
  onToggle: () => void
  act: Act
  onDetails: () => void
  picked?: PickedColumn | null
  onColumn?: (column: PickedColumn) => void
}

function TableLine({
  env,
  table,
  open,
  onToggle,
  act,
  onDetails,
  picked,
  onColumn,
}: TableProps) {
  const Chevron = open ? ChevronDownIcon : ChevronRightIcon
  return (
    <li>
      <div className="group relative">
        <Button
          variant="item"
          aria-expanded={open}
          title={[table.sql, table.description].filter(Boolean).join('. ')}
          onClick={onToggle}
          className="min-h-7 gap-1.5 px-2 py-0 group-focus-within:pr-14 group-hover:pr-14 pointer-coarse:pr-14"
        >
          <Chevron className="size-3 text-faint" />
          <span className="truncate font-mono text-[12.5px]">{table.name}</span>
        </Button>
        <span className="absolute inset-y-0 right-0.5 flex items-center opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100">
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label={`About ${table.sql}`}
            title="About it"
            onClick={onDetails}
          >
            <InfoIcon className="size-3" />
          </Button>
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label={`${act.label}: ${table.sql}`}
            title={act.blocked ?? act.label}
            disabled={act.blocked !== undefined}
            onClick={() => act.run(table)}
          >
            <TableIcon className="size-3" />
          </Button>
        </span>
      </div>
      {open ? (
        <Columns
          env={env}
          table={table}
          act={act}
          picked={picked}
          onColumn={onColumn}
        />
      ) : null}
    </li>
  )
}

/** Columns whose name matches what was typed. Tables are found without asking. */
function useColumnHits(env: string, words: string) {
  const [hits, setHits] = React.useState<{
    words: string
    items: Array<CatalogHit>
  } | null>(null)
  React.useEffect(() => {
    if (words.length < 2) return
    let wanted = true
    const timer = setTimeout(() => {
      searchCatalog({ data: { env, q: words.slice(0, 64) } }).then(
        (found) =>
          wanted &&
          setHits({
            words,
            items:
              found.state === 'ok'
                ? found.data.items.filter((item) => item.column)
                : [],
          }),
        // Tables are still found by name.
        () => undefined,
      )
    }, 300)
    return () => {
      wanted = false
      clearTimeout(timer)
    }
  }, [env, words])
  return hits?.words === words ? hits.items : []
}

export function TableTree({
  env,
  tables,
  truncated = false,
  act,
  picked,
  onColumn,
  children,
}: {
  env: string
  tables: Array<PickTable>
  /** There are more tables than were read. */
  truncated?: boolean
  act: Act
  picked?: PickedColumn | null
  /** Shows more about a column. Without it, columns are only listed. */
  onColumn?: (column: PickedColumn) => void
  /** Below the tables, such as saved queries. A search hides it. */
  children?: React.ReactNode
}) {
  const [typed, setTyped] = React.useState('')
  const [open, setOpen] = React.useState<ReadonlySet<string>>(new Set())
  const [about, setAbout] = React.useState<PickTable | null>(null)
  const lately = useRemembered(key(env), parse)
  const words = typed.trim().toLowerCase()
  const hits = useColumnHits(env, words)
  const groups = React.useMemo(() => groupTables(tables), [tables])
  const near = React.useMemo(() => nearTables(tables, lately), [tables, lately])
  const toggle = (id: string) =>
    setOpen((before) => {
      const after = new Set(before)
      if (!after.delete(id)) after.add(id)
      return after
    })
  const run: Act = {
    ...act,
    run: (table) => {
      remember(
        key(env),
        [table.sql, ...lately.filter((sql) => sql !== table.sql)].slice(0, 5),
      )
      act.run(table)
    },
  }
  const line = (table: PickTable, place: string) => (
    <TableLine
      key={table.sql}
      env={env}
      table={table}
      open={open.has(`${place}:${table.sql}`)}
      onToggle={() => toggle(`${place}:${table.sql}`)}
      act={run}
      onDetails={() => setAbout(table)}
      picked={picked}
      onColumn={onColumn}
    />
  )
  const found = words
    ? tables.filter((table) =>
        `${table.schema}.${table.name}`.toLowerCase().includes(words),
      )
    : []
  const byColumn = hits.flatMap((hit) => {
    const table = tables.find(
      (each) => each.schema === hit.schema_name && each.name === hit.table,
    )
    return table && !found.includes(table)
      ? [{ table, column: hit.column }]
      : []
  })
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <SearchInput
        value={typed}
        onChange={(event) => setTyped(event.target.value)}
        placeholder={`Search ${counted(tables.length, 'table')}`}
        aria-label="Search tables and columns"
      />
      {words ? (
        <>
          <Listed title={found.length ? counted(found.length, 'table') : null}>
            {found.slice(0, 100).map((table) => line(table, 'found'))}
          </Listed>
          {byColumn.length ? (
            <Listed title="With a column like that">
              {[...new Set(byColumn.map((hit) => hit.table))].map((table) =>
                line(table, 'column'),
              )}
            </Listed>
          ) : null}
          {found.length || byColumn.length ? null : (
            <Said className="px-2">Nothing here is called that.</Said>
          )}
        </>
      ) : (
        <>
          {near.tables.length && tables.length > 8 ? (
            <Listed title={near.title}>
              {near.tables.map((table) => line(table, 'near'))}
            </Listed>
          ) : null}
          <Listed
            title={
              truncated
                ? `The first ${number(tables.length)} tables`
                : groups.length > 1
                  ? `All ${counted(tables.length, 'table')}`
                  : counted(tables.length, 'table')
            }
          >
            {groups.length === 1
              ? groups[0].tables.map((table) => line(table, 'all'))
              : groups.map((group) => {
                  const expanded = open.has(group.key)
                  const Chevron = expanded ? ChevronDownIcon : ChevronRightIcon
                  return (
                    <li key={group.key}>
                      <Button
                        variant="item"
                        aria-expanded={expanded}
                        onClick={() => toggle(group.key)}
                        className="min-h-7 gap-1.5 px-2 py-0"
                      >
                        <Chevron className="size-3 text-faint" />
                        <span className="min-w-0 flex-1 truncate">
                          {group.title}
                        </span>
                        <span className="text-[11.5px] text-muted-foreground">
                          {number(group.tables.length)}
                        </span>
                      </Button>
                      {expanded ? (
                        <ul className="m-0 list-none p-0 pl-3">
                          {group.tables.map((table) => line(table, group.key))}
                        </ul>
                      ) : null}
                    </li>
                  )
                })}
          </Listed>
          {children}
        </>
      )}
      <TableDetailsDialog
        env={env}
        table={about}
        act={run}
        onClose={() => setAbout(null)}
      />
    </div>
  )
}

export function Listed({
  title,
  children,
}: {
  title: string | null
  children: React.ReactNode
}) {
  const id = React.useId()
  if (!title) return null
  return (
    <section aria-labelledby={id} className="min-w-0">
      <Heading id={id} level={2} size="label" className="px-2 pb-1">
        {title}
      </Heading>
      <ul className="m-0 list-none p-0">{children}</ul>
    </section>
  )
}
