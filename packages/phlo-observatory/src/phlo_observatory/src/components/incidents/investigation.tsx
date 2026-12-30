/** What phlo recorded when it noticed an incident, beside how the table is doing now. */
import { Link } from '@tanstack/react-router'
import { dayAndClock } from '@/lib/time'
import { JobName } from '@/components/jobs/job-name'
import { sentence } from '@/lib/words'
import { SchemaDecisions } from '@/components/incidents/schema-decisions'
import { Facts } from '@/components/ui/facts'
import { Fold } from '@/components/ui/fold'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Block } from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import { IfPage } from '@/components/phlo/if-page'
import { incidentEvidence } from './evidence'
import { IncidentSignals } from './signals'
import type { AssetSchemaHistory } from '@/lib/data/api/assets'
import type { getIncidentDetail } from '@/lib/data/api/incidents'

type Detail = Awaited<ReturnType<typeof getIncidentDetail>>
type Checks = Extract<Detail['investigation'], { kind: 'checks' }>['checks']

function Columns({
  fields,
}: {
  fields: AssetSchemaHistory['items'][number]['fields']
}) {
  return (
    <DataTable
      label="Columns"
      frameless
      rows={fields}
      rowKey={(field) => field.name}
      columns={[
        {
          key: 'name',
          head: 'Column',
          kind: 'code',
          cell: (field) => field.name,
        },
        {
          key: 'type',
          head: 'Type',
          kind: 'code',
          width: '35%',
          cell: (field) => field.type,
        },
        {
          key: 'required',
          head: 'Can be empty',
          width: '110px',
          cell: (field) => (field.required ? 'No' : 'Yes'),
        },
      ]}
    />
  )
}

/** The columns a table has now, and those it had before. */
function ColumnHistory({ history }: { history: AssetSchemaHistory }) {
  const isNow = (id: number) => id === history.current_schema_id
  const now = history.items.find(({ schema_id }) => isNow(schema_id))
  const before = history.items.filter(({ schema_id }) => !isNow(schema_id))
  return (
    <>
      {now ? (
        <Block title="Its columns now" flush>
          <Columns fields={now.fields} />
        </Block>
      ) : null}
      {before.length ? (
        <Block title="Its columns before">
          {before.map((version) => (
            <Fold
              key={version.schema_id}
              title={`Version ${version.schema_id}, ${version.fields.length} columns`}
            >
              <Columns fields={version.fields} />
            </Fold>
          ))}
        </Block>
      ) : null}
    </>
  )
}

const LATEST = 10

function CheckResults({
  checks,
  env,
  zone,
}: {
  checks: Checks
  env: string
  zone: string
}) {
  return (
    <Block
      title="How its checks went"
      aside={
        checks.executions.length > LATEST ? `The last ${LATEST}` : undefined
      }
      flush={checks.executions.length > 0}
    >
      {checks.executions.length ? (
        <DataTable
          label="How its checks went"
          frameless
          stacks
          rows={checks.executions.slice(0, LATEST)}
          columns={[
            {
              key: 'check',
              head: 'Check',
              cell: (check) => (
                <span className="flex min-w-0 items-center gap-2">
                  <StateMark
                    tone={
                      check.passed === true
                        ? 'ok'
                        : check.passed === false
                          ? 'bad'
                          : 'none'
                    }
                  />
                  <span className="truncate">{check.check_name}</span>
                </span>
              ),
            },
            {
              key: 'result',
              head: 'Went',
              width: '110px',
              className: 'text-muted-foreground',
              cell: (check) =>
                check.passed === true
                  ? 'Passed'
                  : check.passed === false
                    ? 'Failed'
                    : sentence(check.status.toLowerCase()),
            },
            {
              key: 'when',
              head: 'When',
              width: '120px',
              className: 'text-muted-foreground',
              cell: (check) => dayAndClock(check.timestamp, zone),
            },
            {
              key: 'run',
              head: 'Run',
              width: '96px',
              cell: (check) =>
                check.run_id ? (
                  <Link
                    to="/runs/$runId"
                    params={{ runId: check.run_id }}
                    search={{ env }}
                    title={check.run_id}
                  >
                    Open it
                  </Link>
                ) : null,
            },
          ]}
        />
      ) : (
        <Said>
          {checks.definitions.length
            ? 'It has checks, but none of them ran yet.'
            : 'It has no checks.'}
        </Said>
      )}
    </Block>
  )
}

export function Investigation({
  env,
  incident,
  timeline,
  investigation,
  runs,
  zone,
}: Pick<Detail, 'incident' | 'timeline' | 'investigation' | 'runs'> & {
  env: string
  zone: string
}) {
  const kept = timeline.filter((event) => event.kind === 'query_evidence')
  const jobs = 'jobs' in investigation ? investigation.jobs : []
  return (
    <>
      <IncidentSignals
        env={env}
        incident={incident}
        evidence={incidentEvidence(timeline)}
        runs={runs}
        investigation={investigation}
        zone={zone}
      />
      {investigation.kind === 'unavailable' ? (
        <Said tone="bad" className="border-b border-line px-3 py-1.5">
          phlo could not read the table. {investigation.message}
        </Said>
      ) : null}
      {investigation.kind === 'checks' ? (
        <CheckResults checks={investigation.checks} env={env} zone={zone} />
      ) : null}
      <SchemaDecisions
        key={`${env}:${incident.id}`}
        env={env}
        incidentId={incident.id}
        kind={incident.kind}
        assetId={incident.asset_id}
      />
      {investigation.kind === 'columns' && investigation.history ? (
        <ColumnHistory history={investigation.history} />
      ) : null}
      {jobs.length ? (
        <Block
          title={
            jobs.length === 1
              ? 'The job that makes it'
              : 'The jobs that make it'
          }
        >
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {jobs.map((job) => (
              <Link
                key={job.id}
                to="/jobs/$jobName"
                params={{ jobName: job.id }}
                search={{ env }}
                className="font-mono text-[12.5px]"
              >
                <JobName id={job.id} />
              </Link>
            ))}
          </div>
        </Block>
      ) : null}
      <Block title="Questions kept with it">
        {kept.length ? (
          <div className="flex flex-col gap-2.5">
            {kept.map((event) => (
              <Facts
                key={event.id}
                keyWidth={120}
                items={Object.entries(event.payload)
                  .filter(([, value]) => value !== null && value !== '')
                  .map(([key, value]) => [
                    sentence(key.replaceAll('_', ' ')),
                    <span key={key} className="font-mono text-[12.5px]">
                      {String(value)}
                    </span>,
                  ])}
              />
            ))}
          </div>
        ) : (
          <Said>
            None yet.
            <IfPage name="query">
              {' '}
              When you ask something on the{' '}
              <Link to="/query" search={{ env }}>
                Query page
              </Link>
              , you can keep the question with this incident.
            </IfPage>
          </Said>
        )}
      </Block>
    </>
  )
}
