/** What was asked here before: your own SQL to open again, and who else asked something. */
import * as React from 'react'
import { Button } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import { getQueryHistory } from '@/lib/data/api/query'
import { ago } from '@/lib/time'
import { errorWords } from '@/lib/words'

type History = Awaited<ReturnType<typeof getQueryHistory>>
type Asked = History['items'][number]

const firstLine = (sql: string) =>
  sql
    .split('\n')
    .map((line) => line.trim())
    .find(Boolean) ?? ''

/** The same question asked ten times is one line, with the last time. */
const once = (items: Array<Asked>, of: (item: Asked) => string | null) => {
  const seen = new Set<string | null>()
  return items.filter((item) => {
    const what = of(item)
    if (seen.has(what)) return false
    seen.add(what)
    return true
  })
}

function Mine({
  items,
  now,
  onOpen,
}: {
  items: Array<Asked>
  now: string
  onOpen?: (sql: string) => void
}) {
  return (
    <ul className="m-0 list-none p-0">
      {items.map(({ id, sql, completed_at: at }) => (
        <li key={id}>
          <Button
            variant="item"
            title={sql ?? undefined}
            disabled={!onOpen}
            className="h-auto min-h-7 items-baseline gap-2 px-2 py-0.5"
            onClick={() => onOpen?.(sql ?? '')}
          >
            <span className="min-w-0 flex-1 truncate font-mono text-xs">
              {firstLine(sql ?? '')}
            </span>
            <time
              dateTime={at}
              className="shrink-0 text-xs text-muted-foreground"
            >
              {ago(at, now)}
            </time>
          </Button>
        </li>
      ))}
    </ul>
  )
}

export function QueryHistory({
  env,
  after,
  onOpen,
}: {
  env: string
  /** The query that finished last, so that the list looks again after it. */
  after?: string
  /** Opens SQL in a tab. Without it the list is only to read. */
  onOpen?: (sql: string) => void
}) {
  const [history, setHistory] = React.useState<History>()
  const [error, setError] = React.useState<string>()
  React.useEffect(() => {
    let wanted = true
    getQueryHistory({ data: { env } })
      .then((found) => {
        if (!wanted) return
        setHistory(found)
        setError(undefined)
      })
      .catch((reason) => wanted && setError(errorWords(reason)))
    return () => {
      wanted = false
    }
  }, [env, after])
  if (error) return <Said tone="bad">{error}</Said>
  if (!history) return <Said>Looking…</Said>
  if (history.status === 'unavailable')
    return (
      <Said>
        phlo keeps no list here, because its API has no database of its own.
      </Said>
    )
  const now = new Date().toISOString()
  const mine = once(
    history.items.filter(({ sql }) => sql !== null),
    ({ sql }) => sql,
  )
  const others = once(
    history.items.filter(({ sql }) => sql === null),
    ({ asked_by: who }) => who,
  )
  return (
    <section aria-label="What was asked before" className="text-[13px]">
      {mine.length ? (
        <Mine items={mine} now={now} onOpen={onOpen} />
      ) : (
        <Said className="px-2">You have not asked anything here yet.</Said>
      )}
      {others.length ? (
        <>
          <p className="m-0 px-2 pt-2 text-xs text-muted-foreground">
            Others asked something too. Only they see their SQL.
          </p>
          <ul className="m-0 list-none px-2 py-0.5 text-xs">
            {others.map(({ id, asked_by: who, completed_at: at }) => (
              <li key={id} className="flex gap-2">
                <span className="min-w-0 flex-1 truncate" title={who}>
                  {who}
                </span>
                <time dateTime={at} className="text-muted-foreground">
                  {ago(at, now)}
                </time>
              </li>
            ))}
          </ul>
        </>
      ) : null}
      {history.truncated ? (
        <p className="m-0 px-2 pt-1 text-xs text-muted-foreground">
          These come from the last 50 queries that finished.
        </p>
      ) : null}
    </section>
  )
}
