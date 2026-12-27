/** Lists what should always be true of a table, and how each check has gone. */
import { Link } from '@tanstack/react-router'
import { checksOf, outcomeWords } from '@/lib/table-facts'
import { moment, useTimeZone } from '@/lib/time'
import { cn } from '@/lib/utils'
import { are, counted } from '@/lib/words'
import { Dot } from '@/components/phlo/status'
import { Said } from '@/components/ui/notice'
import type { Check } from '@/lib/table-facts'
import type { AssetChecks } from '@/lib/data/api/assets'
import type { Env } from '@/lib/data/types'

const columns =
  '@two/page:grid @two/page:grid-cols-[10px_minmax(0,1.4fr)_minmax(0,1fr)_110px_250px] @two/page:items-center @two/page:gap-4'

const bar = (passed: boolean | null) =>
  passed === null ? 'bg-border' : passed ? 'bg-ok-bar' : 'bg-bad'

function said({ outcome, wrong }: Check) {
  const words = outcomeWords[outcome].words
  return outcome === 'failed' && wrong
    ? `${words}: ${counted(wrong, 'row')} ${are(wrong)} wrong`
    : words
}

function CheckRow({
  check,
  env,
  zone,
  now,
}: {
  check: Check
  env: Env
  zone: string
  now: string
}) {
  const last = check.history.at(-1)
  return (
    <li
      className={cn(
        'flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-line-soft py-2.5 text-[13px] last:border-0',
        columns,
      )}
    >
      <Dot tone={outcomeWords[check.outcome].tone} />
      <span
        className="w-[calc(100%-1.5rem)] min-w-0 @two/page:w-auto"
        title={check.name}
      >
        <span className="block [overflow-wrap:anywhere]">{check.words}</span>
        <span className="block truncate font-mono text-xs text-muted-foreground">
          {check.name}
        </span>
      </span>
      <span className={cn(check.outcome === 'failed' && 'text-bad-text')}>
        {last ? (
          <Link
            to="/runs/$runId"
            params={{ runId: last.run_id }}
            search={{ env }}
            className={cn(check.outcome === 'failed' && 'text-bad-text')}
          >
            {said(check)}
          </Link>
        ) : (
          <span className="text-muted-foreground">{said(check)}</span>
        )}
      </span>
      <span className="text-muted-foreground tabular-nums">
        {check.at ? moment(check.at, zone, now) : ''}
      </span>
      <span
        className="flex gap-[3px]"
        role="img"
        aria-label={`Its last ${counted(check.history.length, 'result')}: ${counted(check.history.filter(({ passed }) => passed).length, 'pass', 'passes')}`}
      >
        {check.history.map((execution) => (
          <span
            key={`${execution.run_id}:${execution.timestamp}`}
            title={`${moment(execution.timestamp, zone, now)}: ${execution.passed === null ? 'could not run' : execution.passed ? 'passed' : 'failed'}`}
            className={cn(
              'h-[18px] w-[9px] rounded-[2px]',
              bar(execution.passed),
            )}
          />
        ))}
      </span>
    </li>
  )
}

export function ChecksTab({
  checks,
  env,
  addCheck,
}: {
  checks: AssetChecks
  env: Env
  addCheck: React.ReactNode
}) {
  const zone = useTimeZone()
  const all = checksOf(checks)
  const now = new Date().toISOString()
  return (
    <div className="flex flex-col gap-4 px-3 py-3 @two/page:p-4">
      <div className="flex flex-wrap items-center gap-3">
        <p className="m-0 text-[13px] text-text-2">
          {all.length
            ? 'These should always be true. They run each time the table loads.'
            : 'It has no checks yet. A check is something that should always be true, such as “every row has an id”. phlo tells you when it stops being true.'}
        </p>
        <span className="@min-[40rem]/page:ml-auto">{addCheck}</span>
      </div>
      {all.length ? (
        <div>
          <div
            aria-hidden
            className={cn(
              'hidden h-8 border-b border-line text-xs text-muted-foreground',
              columns,
            )}
          >
            <span />
            <span>Check</span>
            <span>Now</span>
            <span>Last checked</span>
            <span>Its last 20 results</span>
          </div>
          <ul aria-label="Checks" className="m-0 list-none p-0">
            {all.map((check) => (
              <CheckRow
                key={check.name}
                check={check}
                env={env}
                zone={zone}
                now={now}
              />
            ))}
          </ul>
        </div>
      ) : null}
      {checks.history.status === 'partial' ? (
        <Said>
          Some older results could not be matched to this lakehouse and are left
          out.
        </Said>
      ) : null}
    </div>
  )
}
