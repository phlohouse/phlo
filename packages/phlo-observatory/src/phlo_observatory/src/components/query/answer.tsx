/** What a query brought back: how it went, the rows or a chart of them, and ways to keep them. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import {
  CircleCheckIcon,
  DownloadIcon,
  Loader2Icon,
  TableIcon,
  Undo2Icon,
} from 'lucide-react'
import {
  PlanView,
  ResultsChart,
  ResultsGrid,
  ResultsPivot,
} from '@/components/query/result-views'
import { isRunning, viewOf } from '@/components/query/use-queries'
import { GoBack } from '@/components/assets/history'
import { FileChanges } from '@/components/host/file-changes'
import { getTableVersions } from '@/lib/data/api/assets'
import { restoreDroppedTable } from '@/lib/data/api/dropped-tables'
import { queryRows } from '@/lib/data/api/query'
import { queryDraftChangedSinceAttempt } from '@/lib/query-workspace'
import { moment, span, useTimeZone } from '@/lib/time'
import { FixButton } from '@/components/ask/ask-line'
import { counted, errorWords, number } from '@/lib/words'
import { EmptyState } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { Notice, Said } from '@/components/ui/notice'
import { Segmented } from '@/components/ui/toggle-group'
import type { SqlWriter } from '@/components/ask/ask-line'
import type { Queries, View } from '@/components/query/use-queries'
import type { AssetSnapshots } from '@/lib/data/api/assets'
import type { QueryResult } from '@/lib/data/api/query'
import type { Env } from '@/lib/data/types'
import type { QueryTab } from '@/lib/query-workspace'

/** "3 rows in 0.4 s", "The first 1,000 rows in 2 s" */
export function answerWords(session: NonNullable<QueryTab['session']>) {
  const { result } = session
  if (!result) return ''
  const took =
    (Date.parse(session.updated_at) - Date.parse(session.created_at)) / 1000
  if (session.said) return `Done in ${span(Math.max(0, took))}`
  const rows = result.has_more
    ? `The first ${counted(result.rows.length, 'row')}`
    : counted(result.rows.length, 'row')
  return `${rows} in ${span(Math.max(0, took))}`
}

function How({ tab, isPending }: { tab: QueryTab; isPending: boolean }) {
  if (isPending || isRunning(tab))
    return (
      <span className="flex items-center gap-2">
        <Loader2Icon className="size-3.5 animate-spin" />
        {tab.session?.status === 'cancelling'
          ? 'Stopping…'
          : (tab.session?.doing ?? 'Asking…')}
        {tab.error ? (
          <Said as="span" tone="bad">
            {tab.error}
          </Said>
        ) : null}
      </span>
    )
  if (tab.error) return <span className="text-bad-text">It did not work</span>
  if (tab.session?.status === 'cancelled') return <span>Stopped</span>
  if (tab.session?.result)
    return (
      <span className="flex items-center gap-2 text-ok-text">
        <CircleCheckIcon className="size-3.5" />
        {tab.mode === 'plan'
          ? 'How it is worked out'
          : answerWords(tab.session)}
      </span>
    )
  if (tab.said)
    return (
      <span className="flex items-center gap-2 text-ok-text">
        <CircleCheckIcon className="size-3.5" />
        Done
      </span>
    )
  return <span>Not run yet</span>
}

export function AnswerBar({
  queries: { tab, isPending, show },
  engine,
  canExplain,
  canWrite,
}: {
  queries: Queries
  engine: string
  canExplain: boolean
  /** Whether SQL can change tables here too. */
  canWrite: boolean
}) {
  const options: Array<{ value: View; label: string }> = [
    { value: 'results', label: 'Rows' },
    { value: 'chart', label: 'Chart' },
    { value: 'pivot', label: 'Pivot' },
    ...(canExplain ? [{ value: 'plan' as const, label: 'Plan' }] : []),
  ]
  return (
    <Notice
      tone="quiet"
      strip
      className="@container flex min-h-9 shrink-0 flex-wrap items-center gap-x-4 gap-y-1 py-1"
    >
      <How tab={tab} isPending={isPending} />
      {queryDraftChangedSinceAttempt(tab) ? (
        <span>You changed it since. Run it again.</span>
      ) : null}
      <span
        className="ml-auto hidden text-muted-foreground @min-[40rem]/page:inline"
        title={
          canWrite
            ? `Stops at ${number(queryRows)} rows`
            : `Only reads, and stops at ${number(queryRows)} rows`
        }
      >
        <span data-check="query-engine">{engine}</span>
        <span className="hidden @3xl:inline">
          {canWrite ? '' : ', only reads'}, stops at {number(queryRows)} rows
        </span>
      </span>
      <Segmented
        aria-label="Show the answer as"
        value={viewOf(tab)}
        onValueChange={show}
        options={options}
      />
    </Notice>
  )
}

type Checks = NonNullable<NonNullable<QueryTab['session']>['change']>['checks']

/** How the table's own checks went after someone changed it with SQL. */
function Checked({ checks }: { checks: Checks }) {
  const failed = checks.filter(({ passed }) => passed === false)
  const skipped = checks.filter(({ passed }) => passed === null)
  const passed = checks.length - failed.length - skipped.length
  return (
    <>
      {passed ? (
        <Notice tone="ok" className="w-full">
          {counted(passed, 'check')} passed.
        </Notice>
      ) : null}
      {failed.length ? (
        <Notice tone="bad" className="w-full">
          {number(failed.length)} of {counted(checks.length, 'check')} failed.
          <ul className="mt-1 list-disc pl-4">
            {failed.map(({ name, about, rows }) => (
              <li key={name}>
                {about}: {counted(rows ?? 0, 'row')}{' '}
                {rows === 1 ? 'breaks' : 'break'} this
              </li>
            ))}
          </ul>
        </Notice>
      ) : null}
      {skipped.length ? (
        <Notice tone="quiet" className="w-full">
          {counted(skipped.length, 'check')} did not run. {skipped[0].reason}
        </Notice>
      ) : null}
    </>
  )
}

/** What SQL did to a table, and the way back to how the table was. */
function Changed({
  session,
  env,
}: {
  session: NonNullable<QueryTab['session']>
  env: Env
}) {
  const router = useRouter()
  const [going, setGoing] = React.useState<{
    versions: AssetSnapshots
    chosen: AssetSnapshots['items'][number]
  }>()
  const [trouble, setTrouble] = React.useState<string>()
  const [looking, startLooking] = React.useTransition()
  const zone = useTimeZone()
  const { change, access, said, warning } = session
  const before = change?.version_before
  const [back, setBack] = React.useState<string>()
  const bringBack = (drop_id: string) =>
    startLooking(async () => {
      try {
        const { table } = await restoreDroppedTable({
          data: { env, table: change?.target ?? '', drop_id },
        })
        setTrouble(undefined)
        setBack(table)
        void router.invalidate()
      } catch (error) {
        setTrouble(errorWords(error))
      }
    })
  const find = () =>
    startLooking(async () => {
      try {
        const versions = await getTableVersions({
          data: { env, table: change?.target ?? '' },
        })
        const chosen = versions.items.find(
          ({ snapshot_id: id }) => id === before,
        )
        setTrouble(chosen ? undefined : 'The version before is no longer kept.')
        if (chosen) setGoing({ versions, chosen })
      } catch (error) {
        setTrouble(errorWords(error))
      }
    })
  return (
    <div className="flex min-h-0 flex-1 flex-col items-start gap-3 overflow-y-auto p-4 @two/page:p-5">
      <Notice tone="ok" className="w-full">
        {said}
      </Notice>
      {warning ? (
        <Notice tone="warn" className="w-full">
          {warning}
        </Notice>
      ) : null}
      <Checked checks={change?.checks ?? []} />
      <FileChanges
        files={access?.files ?? []}
        title={(files) => `The lines that changed in ${files}`}
      />
      {before ? (
        <Button variant="outline" disabled={looking} onClick={find}>
          <Undo2Icon /> Go back to the version before
        </Button>
      ) : null}
      {change?.drop_id && !back ? (
        <Button
          variant="outline"
          disabled={looking}
          onClick={() => change.drop_id && bringBack(change.drop_id)}
        >
          <Undo2Icon /> {looking ? 'Bringing it back…' : 'Bring the table back'}
        </Button>
      ) : null}
      {back ? (
        <Notice tone="ok" className="w-full">
          {back} is back, with its rows.
        </Notice>
      ) : null}
      {trouble ? <Said tone="bad">{trouble}</Said> : null}
      {going ? (
        <GoBack
          {...going}
          when={moment(
            new Date(going.chosen.timestamp_ms).toISOString(),
            zone,
            new Date().toISOString(),
          )}
          onClose={(done) => {
            setGoing(undefined)
            if (done) void router.invalidate()
          }}
        />
      ) : null}
    </div>
  )
}

/** What stands where the answer would be: what went wrong, was done, or to do. */
function Without({
  tab,
  canWrite,
  writer,
}: {
  tab: QueryTab
  canWrite: boolean
  writer: SqlWriter
}) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto p-4 @two/page:p-5">
      {tab.error ? (
        <div className="flex flex-col items-start gap-2.5">
          <Notice tone="bad" className="w-full">
            {tab.error}
          </Notice>
          {tab.sql.trim() && !queryDraftChangedSinceAttempt(tab) ? (
            <FixButton writer={writer} error={tab.error} />
          ) : null}
        </div>
      ) : tab.said ? (
        <Notice tone="ok">{tab.said}</Notice>
      ) : (
        <EmptyState
          title={
            tab.session?.status === 'cancelled'
              ? 'You stopped it'
              : 'The answer shows here'
          }
        >
          {canWrite
            ? 'Press Run. SQL can also change the tables that your role lets you.'
            : 'Press Run. A query only reads, so it can’t change anything.'}
        </EmptyState>
      )}
    </div>
  )
}

export function Answer({
  queries,
  env,
  canWrite,
  writer,
  picked,
  onPick,
}: {
  queries: Queries
  env: Env
  canWrite: boolean
  writer: SqlWriter
  /** The row that is shown beside the answer. */
  picked: number | null
  onPick: (at: number) => void
}) {
  const { tab, isPending, shape } = queries
  const result = tab.session?.result
  if (isPending || isRunning(tab)) return <div className="min-h-0 flex-1" />
  if (tab.error || !result)
    return <Without tab={tab} canWrite={canWrite} writer={writer} />
  if (tab.session?.said)
    return <Changed key={tab.session.id} session={tab.session} env={env} />
  const view = viewOf(tab)
  return (
    <div className="flex min-h-[320px] flex-1 flex-col @two/page:min-h-0">
      {tab.session?.warning ? (
        <Notice
          tone={view === 'plan' ? 'quiet' : 'warn'}
          strip
          className="shrink-0 border-t-0"
        >
          {tab.session.warning}
        </Notice>
      ) : null}
      {view === 'plan' ? (
        <PlanView result={result} />
      ) : view === 'pivot' ? (
        <ResultsPivot
          result={result}
          config={tab.view}
          onConfigChange={shape}
        />
      ) : view === 'chart' ? (
        <ResultsChart
          result={result}
          config={tab.view}
          onConfigChange={shape}
        />
      ) : result.rows.length ? (
        <ResultsGrid result={result} picked={picked} onPick={onPick} />
      ) : (
        <div className="p-4 @two/page:p-5">
          <EmptyState title="No rows">
            It worked, and nothing matches what you asked for.
          </EmptyState>
        </div>
      )}
    </div>
  )
}

/** What went wrong around the query. The answer below it is as good as it was. */
export function Trouble({
  queries: { tab, isPending, forgive, openTheirs },
  onCopy,
}: {
  queries: Queries
  /** Asks for a name to save one's own text under. */
  onCopy: () => void
}) {
  const { trouble } = tab
  if (!trouble) return null
  return (
    <Notice
      tone={trouble.saved ? 'warn' : 'bad'}
      strip
      className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1"
    >
      <span className="min-w-0 flex-1 basis-60">{trouble.words}</span>
      {trouble.saved === 'changed' ? (
        <Button
          variant="link"
          disabled={isPending}
          onClick={() => void openTheirs()}
        >
          Open theirs beside mine
        </Button>
      ) : null}
      {trouble.saved ? (
        <Button variant="link" disabled={isPending} onClick={onCopy}>
          Save mine as a new query
        </Button>
      ) : null}
      <Button variant="link" onClick={forgive}>
        Close
      </Button>
    </Notice>
  )
}

function Downloads({
  tab,
  result,
  csv,
}: {
  tab: QueryTab
  result: QueryResult
  csv: Queries['csv']
}) {
  return (
    <>
      <Button
        variant="outline"
        disabled={tab.fetching}
        onClick={() => void csv()}
      >
        <DownloadIcon />{' '}
        {result.has_more
          ? `Download these ${counted(result.rows.length, 'row')}`
          : 'Download'}
      </Button>
      {result.has_more ? (
        <Button
          variant="outline"
          disabled={tab.fetching}
          title="Runs the query again and puts all its rows in a file"
          onClick={() => void csv(true)}
        >
          {tab.fetching ? (
            <Loader2Icon className="animate-spin" />
          ) : (
            <DownloadIcon />
          )}{' '}
          {tab.fetching ? 'Getting the rows…' : 'Download all rows'}
        </Button>
      ) : null}
    </>
  )
}

type Keep = {
  /** Leave it out where notebooks are turned off. */
  onNotebook?: () => void
  /** Leave it out where reports are turned off, or for someone who may not write one. */
  onReport?: () => void
  /** Leave it out where the project has no models. */
  onTable?: () => void
}

const KeepingPlaces = ({ onNotebook, onReport, onTable }: Keep) => (
  <>
    {onNotebook ? (
      <Button variant="outline" onClick={onNotebook}>
        Add to a notebook
      </Button>
    ) : null}
    {onReport ? (
      <Button variant="outline" onClick={onReport}>
        Make a report
      </Button>
    ) : null}
    {onTable ? (
      <Button variant="outline" onClick={onTable}>
        <TableIcon /> Make it a table
      </Button>
    ) : null}
  </>
)

export function KeepBar({
  queries: { tab, csv },
  onNotebook,
  onReport,
  onTable,
}: Keep & { queries: Queries }) {
  if (tab.error || tab.session?.status !== 'completed') return null
  if (tab.session.change?.query && onTable)
    return (
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-line px-3 py-1">
        <span className="mr-auto text-[12.5px] text-muted-foreground">
          Nothing updates this table. Make a model of it to keep it up to date.
        </span>
        <Button variant="outline" onClick={onTable}>
          <TableIcon /> Make it a model
        </Button>
      </div>
    )
  const { result } = tab.session
  // What only looks is no query, so neither a table nor a cell can hold it.
  const onlyLooks = /^\s*(?:describe|desc|show|explain)\b/i.test(
    tab.submittedSql ?? '',
  )
  if (!result?.rows.length || tab.mode === 'plan') return null
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-line px-3 py-1">
      <span className="mr-auto text-[12.5px] text-muted-foreground">
        Want to keep this answer?
      </span>
      {onlyLooks ? null : (
        <KeepingPlaces {...{ onNotebook, onReport, onTable }} />
      )}
      <Downloads tab={tab} result={result} csv={csv} />
    </div>
  )
}
