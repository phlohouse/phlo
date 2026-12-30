/** What was measured when phlo noticed an incident, first on the page about it. */
import { Link } from '@tanstack/react-router'
import { BranchesLink } from '@/components/branches/branches-link'
import { dayAndClock, span } from '@/lib/time'
import { counted, number, sentence } from '@/lib/words'
import { FactStrip, Facts } from '@/components/ui/facts'
import { ColumnBars } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Block } from '@/components/ui/split'
import { IfPage } from '@/components/phlo/if-page'
import { AuditRows, incidentFailureSql } from './audit-rows'
import { evidenceObject, incidentEvidenceNumber } from './evidence'
import type { getIncidentDetail } from '@/lib/data/api/incidents'

type Detail = Awaited<ReturnType<typeof getIncidentDetail>>

type SignalProps = Pick<Detail, 'incident' | 'runs' | 'investigation'> & {
  env: string
  evidence: Record<string, unknown>
  zone: string
}

const NOT_KNOWN = 'Not known'
const text = (value: unknown) =>
  typeof value === 'string' && value ? value : undefined

export function IncidentSignals(props: SignalProps) {
  const kind = props.incident.kind.toLowerCase()
  if (/audit|check|quality/.test(kind)) return <CheckSignals {...props} />
  if (/performance|slow|duration/.test(kind)) return <SlowSignals {...props} />
  if (/merge/.test(kind)) return <MergeSignals {...props} />
  if (/freshness/.test(kind)) return <LateSignals {...props} />
  return null
}

/** The question to start from: all of the table, or only the rows that fail when phlo knows which. */
function questions(
  investigation: Detail['investigation'],
  check: unknown,
): { all?: string; failing?: string } {
  const asset = 'asset' in investigation ? investigation.asset : undefined
  if (!asset?.relation) return {}
  const name = asset.relation
    .split('.')
    .map((part) => `"${part.replaceAll('"', '""')}"`)
    .join('.')
  return {
    all: `SELECT *\nFROM ${name}\nLIMIT 100`,
    failing: incidentFailureSql(asset.relation, asset.columns ?? [], check),
  }
}

function CheckSignals({
  env,
  evidence,
  investigation,
  incident,
  zone,
}: SignalProps) {
  const failing = incidentEvidenceNumber(evidence, 'failing_rows')
  const checked = incidentEvidenceNumber(evidence, 'rows_checked')
  // Someone who opened it by hand checked nothing.
  if (!text(evidence.check) && failing === undefined) return null
  const { all, failing: sql } = questions(investigation, evidence.check)
  return (
    <>
      <FactStrip
        items={[
          ['The check', text(evidence.check) ?? NOT_KNOWN],
          [
            'Rows that failed',
            failing === undefined
              ? NOT_KNOWN
              : checked === undefined
                ? number(failing)
                : `${number(failing)} of ${number(checked)}`,
          ],
          [
            'It went',
            sentence(text(evidence.status)?.toLowerCase() ?? NOT_KNOWN),
          ],
        ]}
      />
      {sql ? (
        <AuditRows
          key={`${env}:${incident.id}`}
          env={env}
          sql={sql}
          zone={zone}
        />
      ) : (
        <Block
          title="The rows that fail"
          aside={
            <IfPage name="query">
              <Link to="/query" search={{ env, sql: all }}>
                Look in the table
              </Link>
            </IfPage>
          }
        >
          <Said>
            The check counted them, but did not say which rows they are. The
            table can have changed since then.
          </Said>
        </Block>
      )}
    </>
  )
}

const MOST = 24

function SlowSignals({ env, evidence, runs, incident, zone }: SignalProps) {
  const took = incidentEvidenceNumber(evidence, 'elapsed_seconds')
  const most = incidentEvidenceNumber(evidence, 'fixture_threshold_seconds')
  const measured = runs.items
    .flatMap((run) =>
      run.duration_seconds === null
        ? []
        : [
            {
              seconds: run.duration_seconds,
              at: run.started_at ?? run.created_at,
            },
          ],
    )
    .sort((a, b) => Date.parse(a.at) - Date.parse(b.at))
    .slice(-MOST)
  return (
    <>
      <FactStrip
        items={[
          ['It took', took === undefined ? NOT_KNOWN : span(took)],
          ['It may take', most === undefined ? NOT_KNOWN : span(most)],
          ['Runs since', runsSince(runs.items, incident.created_at)],
        ]}
      />
      <Block
        title="How long its runs take"
        aside={
          <Link to="/jobs/timeline" search={{ env }}>
            See them next to other runs
          </Link>
        }
      >
        {measured.length ? (
          <div style={{ maxWidth: 32 * measured.length }}>
            <ColumnBars
              label={`How long the last ${counted(measured.length, 'run')} took`}
              tone="quiet"
              className="h-16"
              bars={measured.map(({ seconds, at }) => ({
                value: seconds,
                bad: most !== undefined && seconds > most ? seconds : 0,
                says: `${dayAndClock(at, zone)}: ${span(seconds)}`,
              }))}
            />
          </div>
        ) : (
          <Said>phlo has not timed a run of it yet.</Said>
        )}
      </Block>
    </>
  )
}

const runsSince = (items: Detail['runs']['items'], since: string) =>
  number(
    items.filter((run) => Date.parse(run.created_at) > Date.parse(since))
      .length,
  )

function MergeSignals({ env, evidence, incident }: SignalProps) {
  const from = text(evidence.source) ?? text(evidence.source_ref)
  const to = text(evidence.target) ?? text(evidence.target_ref)
  const branch = (name: string | undefined, commit: unknown) => (
    <>
      <span className="font-mono text-[12.5px]">{name ?? NOT_KNOWN}</span>
      {text(commit) ? (
        <span className="ml-2 font-mono text-[12px] text-muted-foreground">
          {text(commit)?.slice(0, 12)}
        </span>
      ) : null}
    </>
  )
  return (
    <Block
      title="A branch that could not be merged"
      aside={
        <BranchesLink search={{ env, branch: from }}>
          Open the branch
        </BranchesLink>
      }
    >
      <Facts
        keyWidth={96}
        items={[
          ['Branch', branch(from, evidence.source_hash)],
          ['Into', branch(to, evidence.target_hash)],
          [
            'Table',
            <span key="table" className="font-mono text-[12.5px]">
              {incident.asset_id}
            </span>,
          ],
          [
            'Why not',
            text(evidenceObject(evidence.response).message) ??
              'The catalogue did not say',
          ],
        ]}
      />
    </Block>
  )
}

/** How often a table should be updated, when that was agreed. */
function everySeconds(
  evidence: SignalProps['evidence'],
  investigation: Detail['investigation'],
) {
  const { freshness_sla_seconds: then } = evidence
  if (typeof then === 'number') return then
  return 'asset' in investigation
    ? (investigation.asset.freshness_sla_seconds ?? undefined)
    : undefined
}

const freshness: Record<string, string> = {
  fresh: 'Up to date',
  stale: 'Late',
}

function LateSignals({
  env,
  evidence,
  investigation,
  runs,
  zone,
}: SignalProps) {
  const asset = 'asset' in investigation ? investigation.asset : undefined
  const every = everySeconds(evidence, investigation)
  const failed = runs.items.filter((run) => run.status === 'FAILURE')
  const worked = text(evidence.successful_run_id)
  return (
    <>
      <FactStrip
        items={[
          ['Is now', freshness[asset?.freshness_status ?? ''] ?? NOT_KNOWN],
          [
            'Updated last',
            asset?.last_materialization_at
              ? dayAndClock(asset.last_materialization_at, zone)
              : NOT_KNOWN,
          ],
          ['Should be every', every === undefined ? 'Not set' : span(every)],
        ]}
      />
      <Block title="Why it was late">
        {failed.length ? (
          <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
            {failed.slice(0, 6).map((run) => (
              <li key={run.run_id}>
                <Link
                  to="/runs/$runId"
                  params={{ runId: run.run_id }}
                  search={{ env }}
                >
                  A run failed on{' '}
                  {dayAndClock(run.started_at ?? run.created_at, zone)}
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <Said>
            None of its runs failed that phlo knows of. A run that works can
            still bring old data in, when the place it comes from is late.
          </Said>
        )}
        {worked ? (
          <Said className="mt-1">
            The{' '}
            <Link
              to="/runs/$runId"
              params={{ runId: worked }}
              search={{ env }}
              title={worked}
            >
              last run that worked
            </Link>{' '}
            before it was noticed.
          </Said>
        ) : null}
      </Block>
    </>
  )
}
