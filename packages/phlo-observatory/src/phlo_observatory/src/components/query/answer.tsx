/** What a query brought back: how it went, the rows or a chart of them, and ways to keep them. */
import {
  CircleCheckIcon,
  DownloadIcon,
  Loader2Icon,
  TableIcon,
} from 'lucide-react'
import {
  PlanView,
  ResultsChart,
  ResultsGrid,
  ResultsPivot,
} from '@/components/query/result-views'
import { isRunning, viewOf } from '@/components/query/use-queries'
import { queryRows } from '@/lib/data/api/query'
import { queryDraftChangedSinceAttempt } from '@/lib/query-workspace'
import { span } from '@/lib/time'
import { counted, number } from '@/lib/words'
import { EmptyState } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { Notice, Said } from '@/components/ui/notice'
import { Segmented } from '@/components/ui/toggle-group'
import type { Queries, View } from '@/components/query/use-queries'
import type { QueryTab } from '@/lib/query-workspace'

/** "3 rows in 0.4 s", "The first 1,000 rows in 2 s" */
export function answerWords(session: NonNullable<QueryTab['session']>) {
  const { result } = session
  if (!result) return ''
  const took =
    (Date.parse(session.updated_at) - Date.parse(session.created_at)) / 1000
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
        {tab.session?.status === 'cancelling' ? 'Stopping…' : 'Asking…'}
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
  return <span>Not run yet</span>
}

export function AnswerBar({
  queries: { tab, isPending, show },
  engine,
  canExplain,
}: {
  queries: Queries
  engine: string
  canExplain: boolean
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
        className="ml-auto hidden text-muted-foreground sm:inline"
        title={`Only reads, and stops at ${number(queryRows)} rows`}
      >
        {engine}
        <span className="hidden @3xl:inline">
          , only reads, stops at {number(queryRows)} rows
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

export function Answer({
  queries,
  picked,
  onPick,
}: {
  queries: Queries
  /** The row that is shown beside the answer. */
  picked: number | null
  onPick: (at: number) => void
}) {
  const { tab, isPending, shape } = queries
  const result = tab.session?.result
  if (isPending || isRunning(tab)) return <div className="min-h-0 flex-1" />
  if (tab.error || !result)
    return (
      <div className="min-h-0 flex-1 overflow-y-auto p-4 lg:p-5">
        {tab.error ? (
          <Notice tone="bad">{tab.error}</Notice>
        ) : (
          <EmptyState
            title={
              tab.session?.status === 'cancelled'
                ? 'You stopped it'
                : 'The answer shows here'
            }
          >
            Press Run. A query only reads, so it can’t change anything.
          </EmptyState>
        )}
      </div>
    )
  const view = viewOf(tab)
  return (
    <div className="flex min-h-[320px] flex-1 flex-col lg:min-h-0">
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
        <div className="p-4 lg:p-5">
          <EmptyState title="No rows">
            It worked, and nothing matches what you asked for.
          </EmptyState>
        </div>
      )}
    </div>
  )
}

export function KeepBar({
  queries: { tab, csv },
  onNotebook,
  onTable,
}: {
  queries: Queries
  /** Leave it out where notebooks are turned off. */
  onNotebook?: () => void
  /** Leave it out where the project has no models. */
  onTable?: () => void
}) {
  if (!tab.session?.result?.rows.length || tab.mode === 'plan') return null
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-line px-3 py-1">
      <span className="mr-auto text-[12.5px] text-muted-foreground">
        Want to keep this answer?
      </span>
      {onNotebook ? (
        <Button variant="outline" onClick={onNotebook}>
          Add to a notebook
        </Button>
      ) : null}
      {onTable ? (
        <Button variant="outline" onClick={onTable}>
          <TableIcon /> Make it a table
        </Button>
      ) : null}
      <Button variant="outline" onClick={() => void csv()}>
        <DownloadIcon /> Download
      </Button>
    </div>
  )
}
