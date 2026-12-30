/** Tries a change on a private copy of the lakehouse, where it was offered, and says how it went. */
import * as React from 'react'
import { didNotBuild, tableWords, triedFor, verdicts } from '@/lib/changes'
import { getChange, runChange } from '@/lib/data/api/changes'
import { isOver } from '@/lib/data/api/host'
import { span } from '@/lib/time'
import { readAgain, useRead } from '@/lib/use-read'
import { errorWords, tableName } from '@/lib/words'
import { ActionButton } from '@/components/phlo/action-button'
import { Dot } from '@/components/phlo/status'
import { Said } from '@/components/ui/notice'
import { Line, Lines } from '@/components/ui/split'
import type { Change, ChangeTry } from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'

const looksEvery = 1500
const goesOn = ({ job, tries }: Change) =>
  Boolean(job && !isOver(job)) || tries.at(0)?.status === 'running'

// The first look and a second one, where a page is drawn twice, ask for it once.
const asked = new Set<string>()

export function Tried({
  env,
  change: id,
  busy,
  onLive,
}: {
  env: Env
  /** The change that it was kept as. */
  change: string
  busy: boolean
  onLive: () => void
}) {
  const key = ['change', env, id]
  const [error, setError] = React.useState<string | null>(null)
  const { value: change, error: unread } = useRead(
    key,
    () => getChange({ data: { env, id } }),
    true,
    { every: (now) => (!now || goesOn(now) ? looksEvery : undefined) },
  )
  const start = React.useCallback(async () => {
    setError(null)
    try {
      await runChange({ data: { env, id, what: 'try' } })
    } catch (reason) {
      setError(errorWords(reason))
    }
    await readAgain('change', env, id)
  }, [env, id])
  const untried = change && !change.tries.length && !change.job
  React.useEffect(() => {
    if (!untried || asked.has(id)) return
    asked.add(id)
    void start()
  }, [untried, id, start])
  if (!change)
    return <Said tone={unread ? 'bad' : 'quiet'}>{unread ?? 'Looking…'}</Said>
  if (change.live) return <Said>It is live.</Said>
  const last = change.tries.at(0)
  if (goesOn(change) || (untried && !error))
    return <Said>Trying it on a private copy…</Said>
  return (
    <div className="flex flex-col gap-2">
      {last ? <HowItWent run={last} /> : null}
      <Said tone="bad">{error ?? whyNot(change)}</Said>
      {change.review_required ? (
        <Said>Someone else has to approve it. Ask for that in the change.</Said>
      ) : (
        <div className="flex flex-wrap items-center gap-1.5">
          {last?.status === 'success' ? (
            <ActionButton
              size="sm"
              operation="v1_change_live"
              disabled={busy}
              onClick={onLive}
            >
              Put it live
            </ActionButton>
          ) : (
            <ActionButton
              size="sm"
              variant="outline"
              operation="v1_change_try"
              onClick={() => void start()}
            >
              Try it again
            </ActionButton>
          )}
        </div>
      )}
    </div>
  )
}

/** The computer can also give up before there is anything to try. */
const whyNot = ({ job, tries }: Change) =>
  tries.length || job?.state === 'done' ? null : (job?.said ?? null)

function HowItWent({ run }: { run: ChangeTry }) {
  if (run.status === 'interrupted')
    return <Said>The try was cut off before its end.</Said>
  const why =
    run.error ?? run.assets.find((asset) => asset.reason ?? asset.error)
  return (
    <Lines label="Tried on a private copy">
      {verdicts(run).map(({ tone, words, about }) => (
        <Line
          key={words}
          wraps
          mark={<Dot tone={tone} />}
          aside={
            tone === 'ok' && words === 'It builds' ? span(triedFor(run)) : null
          }
        >
          {words}
          {about ? (
            <span className="text-muted-foreground">: {about}</span>
          ) : null}
        </Line>
      ))}
      {didNotBuild(run) ? (
        <Line wraps mark={<Dot tone="neutral" />}>
          {typeof why === 'string' ? why : (why?.reason ?? why?.error)}
        </Line>
      ) : (
        run.tables.map((table) => (
          <Line key={table.table} wraps mark={<Dot tone="neutral" />}>
            <span className="font-mono text-[12.5px]">
              {tableName(table.table)}
            </span>
            : {tableWords(table)}
          </Line>
        ))
      )}
    </Lines>
  )
}
