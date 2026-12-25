/** Turns plain words into SQL, in the editor below it. */
import * as React from 'react'
import { ArrowUpIcon, SparklesIcon, SquareIcon, Undo2Icon } from 'lucide-react'
import { writtenSqlSchema } from '@/lib/data/api/assistant'
import { useAsk } from '@/lib/use-ask'
import { listed } from '@/lib/words'
import { cn } from '@/lib/utils'
import { useAssistant } from '@/components/ask/assistant'
import { Button } from '@/components/ui/button'
import { BareInput } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import type { NewAsk } from '@/lib/data/api/assistant'

type Written = {
  sql: string
  before: string
  said: string
  tables: Array<string>
  problem: string | null
}

export type SqlWriter = ReturnType<typeof useSqlWriter>

/** Writes and repairs the SQL of one editor. It runs nothing. */
export function useSqlWriter({
  of,
  sql,
  onWrite,
}: {
  /** Which text it is. What was written for one is not about the next. */
  of: string
  sql: string
  onWrite: (sql: string) => void
}) {
  const { env, ready } = useAssistant()
  const asking = useAsk(env)
  const [written, setWritten] = React.useState<Written | null>(null)
  const now = React.useRef({ sql, onWrite })
  now.current = { sql, onWrite }
  const { stop } = asking
  const latest = React.useRef(stop)
  latest.current = stop
  React.useEffect(
    () => () => {
      latest.current()
      setWritten(null)
    },
    [of],
  )
  const write = async (ask: NewAsk) => {
    setWritten(null)
    const done = await asking.ask(ask)
    const made = writtenSqlSchema.safeParse(done?.result)
    if (!made.success || !made.data.sql.trim()) return
    const { note, tables, problem } = made.data
    // Someone can have gone on typing. Undo gives them that back.
    const before = now.current.sql
    setWritten({ sql: made.data.sql, before, said: note, tables, problem })
    now.current.onWrite(made.data.sql)
  }
  const fresh = written !== null && written.sql === sql
  return {
    ready,
    busy: asking.busy,
    doing: asking.doing,
    trouble: asking.trouble,
    written,
    stop: asking.stop,
    /** What was there before, for the editor to colour the lines that are new. */
    before: fresh && written.before.trim() ? written.before : undefined,
    ask: (text: string) =>
      write({ kind: 'sql', text, ...(sql.trim() ? { sql } : {}) }),
    fix: (error: string) =>
      write({ kind: 'fix', sql, error: error.slice(0, 8000) }),
    undo: fresh
      ? () => {
          onWrite(written.before)
          setWritten(null)
        }
      : undefined,
  }
}

/** The line itself, with what was done below it. */
export function AskLine({
  writer,
  run,
  className,
}: {
  writer: SqlWriter
  /** How the SQL is run here, such as "press Run". */
  run: string
  className?: string
}) {
  const [text, setText] = React.useState('')
  if (!writer.ready) return null
  const { busy, written, trouble } = writer
  return (
    <div className={cn('shrink-0 border-b border-line text-[13px]', className)}>
      <form
        className="flex items-center gap-2 px-3 py-1.5 focus-within:bg-primary-soft"
        onSubmit={(event) => {
          event.preventDefault()
          if (!busy && text.trim()) void writer.ask(text.trim())
        }}
      >
        <SparklesIcon className="size-3.5 shrink-0 text-link" aria-hidden />
        <BareInput
          aria-label="Say what you want to know"
          placeholder="Say what you want to know, or what to change in the SQL"
          className="h-8 flex-1 text-[13px] lg:h-6"
          maxLength={8000}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        {busy ? (
          <Button
            type="button"
            size="icon-xs"
            variant="secondary"
            aria-label="Stop"
            title="Stop"
            onClick={writer.stop}
          >
            <SquareIcon className="fill-current" />
          </Button>
        ) : (
          // Its own key: a click that stops must not become one that sends.
          <Button
            key="send"
            type="submit"
            size="icon-xs"
            variant={text.trim() ? 'default' : 'secondary'}
            aria-label="Write the SQL"
            disabled={!text.trim()}
          >
            <ArrowUpIcon />
          </Button>
        )}
      </form>
      {busy || trouble || written ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft bg-sunken px-3 py-1.5 text-text-2">
          {busy ? (
            <Said as="span">{writer.doing}…</Said>
          ) : trouble ? (
            <Said as="span" tone="bad">
              {trouble}
            </Said>
          ) : written ? (
            <Did written={written} run={run} />
          ) : null}
          {writer.undo && !busy ? (
            <Button
              variant="link"
              className="text-[12.5px]"
              onClick={writer.undo}
            >
              <Undo2Icon /> Undo
            </Button>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

function Did({ written, run }: { written: Written; run: string }) {
  const { said, tables, problem, before } = written
  return (
    <div
      role="status"
      className="min-w-0 flex-1 basis-60 [overflow-wrap:anywhere]"
    >
      {said ||
        `${before.trim() ? 'Changed' : 'Written'}${tables.length ? `, from ${listed(tables)}` : ''}.`}{' '}
      {problem ? (
        <span className="text-warn-ink">
          The query engine does not take it yet: {problem}
        </span>
      ) : (
        `Check it, then ${run}.`
      )}
    </div>
  )
}

/** Below an error of SQL that someone ran. */
export function FixButton({
  writer,
  error,
}: {
  writer: SqlWriter | undefined
  error: string
}) {
  return writer?.ready ? (
    <Button
      variant="outline"
      disabled={writer.busy}
      onClick={() => void writer.fix(error)}
    >
      <SparklesIcon /> {writer.busy ? 'Working on it…' : 'Fix it'}
    </Button>
  ) : null
}
