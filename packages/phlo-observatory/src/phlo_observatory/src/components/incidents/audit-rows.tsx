/** The rows of a table that fail its check now, read when someone asks. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { clock } from '@/lib/time'
import { getQuerySession, submitQuery } from '@/lib/data/api/query'
import { Button } from '@/components/ui/button'
import { DataTable } from '@/components/ui/table'
import { Block } from '@/components/ui/split'
import { Said } from '@/components/ui/notice'
import { IfPage } from '@/components/phlo/if-page'
import type { Column } from '@/components/ui/table'
import type { QueryResult, QuerySession } from '@/lib/data/api/query'

export function incidentFailureSql(
  relation: string,
  columns: Array<{ name: string; type: string | null }>,
  check: unknown,
) {
  const result = columns.find((column) => column.name === 'in_spec')
  if (check !== 'within_spec' || !result || !/bool/i.test(result.type ?? ''))
    return undefined
  const quoted = relation
    .split('.')
    .map((part) => `"${part.replaceAll('"', '""')}"`)
    .join('.')
  const order = columns.some((column) => column.name === 'sample_id')
    ? '\nORDER BY "sample_id"'
    : ''
  return `SELECT *\nFROM ${quoted}\nWHERE "in_spec" = FALSE${order}\nLIMIT 100`
}

function useIncidentQuery(env: string) {
  const [session, setSession] = React.useState<QuerySession>()
  const [error, setError] = React.useState<string>()
  const [submitting, setSubmitting] = React.useState(false)
  const mounted = React.useRef(true)
  React.useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  const running =
    session && ['queued', 'running', 'cancelling'].includes(session.status)
  React.useEffect(() => {
    if (!running || !session) return
    let active = true
    const timer = setTimeout(() => {
      void getQuerySession({ data: { env, id: session.id } })
        .then((next) => {
          if (active) {
            setSession(next)
            setError(undefined)
          }
        })
        .catch((caught: unknown) => {
          if (active)
            setError(
              caught instanceof Error
                ? caught.message
                : 'phlo could not see how the question is doing.',
            )
        })
    }, 600)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [env, session, running])
  async function start(sql: string) {
    setSubmitting(true)
    setError(undefined)
    try {
      const next =
        running && session
          ? await getQuerySession({ data: { env, id: session.id } })
          : await submitQuery({ data: { env, sql } })
      if (mounted.current) setSession(next)
    } catch (caught) {
      if (mounted.current)
        setError(
          caught instanceof Error
            ? caught.message
            : 'phlo could not read the rows.',
        )
    } finally {
      if (mounted.current) setSubmitting(false)
    }
  }
  return { session, error, pending: submitting || (!!running && !error), start }
}

/** Which batch, assay or analyst has most of the rows that fail. */
function AuditFailureGroups({ result }: { result: QueryResult }) {
  const column = ['batch_id', 'assay', 'analyst'].find((name) =>
    result.columns.some((item) => item.name === name),
  )
  if (!column || !result.rows.length) return null
  const counts = new Map<string, number>()
  for (const row of result.rows) {
    const value = String(row[column] ?? 'Nothing')
    counts.set(value, (counts.get(value) ?? 0) + 1)
  }
  const groups = [...counts].sort((a, b) => b[1] - a[1]).slice(0, 8)
  const max = Math.max(...groups.map(([, count]) => count))
  return (
    <Block
      title={`By ${column.replaceAll('_', ' ')}`}
      aside={
        [
          groups.length < counts.size
            ? `The 8 biggest of ${counts.size}`
            : undefined,
          result.has_more
            ? `counts only the first ${result.rows.length} rows`
            : undefined,
        ]
          .filter(Boolean)
          .join(', ') || undefined
      }
    >
      <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {groups.map(([label, count]) => (
          <li
            key={label}
            className="grid grid-cols-[minmax(80px,130px)_1fr_36px] items-center gap-3"
          >
            <span className="truncate font-mono text-[12.5px]" title={label}>
              {label}
            </span>
            <span className="h-1.5 overflow-hidden rounded-sm bg-soft">
              <span
                className="block h-full rounded-sm bg-bad"
                style={{ width: `${(count / max) * 100}%` }}
              />
            </span>
            <span className="text-right tabular-nums">{count}</span>
          </li>
        ))}
      </ul>
    </Block>
  )
}

const SHOWN = 8

function FailingRowsTable({ result }: { result: QueryResult }) {
  const preferred = [
    'sample_id',
    'batch_id',
    'plate_id',
    'assay',
    'result_value',
    'spec_lower',
    'spec_upper',
  ]
  const columns = preferred.filter((name) =>
    result.columns.some((column) => column.name === name),
  )
  const visible = columns.length
    ? columns
    : result.columns.slice(0, 7).map((column) => column.name)
  return (
    <DataTable
      label="The rows that fail now"
      frameless
      rows={result.rows.slice(0, SHOWN)}
      columns={visible.map((name): Column<QueryResult['rows'][number]> => ({
        key: name,
        head: name,
        kind: 'code',
        className: name === 'result_value' && 'text-bad-text',
        cell: (row) => String(row[name] ?? 'NULL'),
      }))}
    />
  )
}

function howMany({ rows, has_more }: QueryResult) {
  const all = `${rows.length}${has_more ? '+' : ''}`
  return rows.length > SHOWN ? `${SHOWN} of ${all}` : all
}

/** What to make of the rows, and when they were read. */
function RowsNote({
  session,
  result,
  zone,
}: {
  session?: QuerySession
  result?: QueryResult | null
  zone: string
}) {
  return (
    <Said>
      {result && !result.rows.length
        ? 'No row fails now.'
        : 'These are the rows that fail now. The table can have changed since the incident was opened.'}
      {session?.status === 'completed'
        ? ` Read at ${clock(session.updated_at, zone)}.`
        : ''}
    </Said>
  )
}

export function AuditRows({
  env,
  sql,
  zone,
}: {
  env: string
  sql: string
  zone: string
}) {
  const { session, error, pending, start } = useIncidentQuery(env)
  const result = session?.status === 'completed' ? session.result : undefined
  const problem = error ?? session?.error
  return (
    <>
      <Block
        title="The rows that fail"
        aside={
          <>
            {result?.rows.length ? howMany(result) : null}
            <IfPage name="query">
              <Link to="/query" search={{ env, sql }}>
                Open in Query
              </Link>
            </IfPage>
            <Button
              variant="link"
              disabled={pending}
              onClick={() => void start(sql)}
            >
              {pending ? 'Looking…' : result ? 'Look again' : 'Look for them'}
            </Button>
          </>
        }
      >
        {problem ? <Said tone="bad">{problem}</Said> : null}
        <RowsNote session={session} result={result} zone={zone} />
      </Block>
      {result?.rows.length ? (
        <>
          <div className="shrink-0 border-b border-line">
            <FailingRowsTable result={result} />
          </div>
          <AuditFailureGroups result={result} />
        </>
      ) : null}
    </>
  )
}
