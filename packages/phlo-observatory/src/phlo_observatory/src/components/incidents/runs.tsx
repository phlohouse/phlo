/** The runs of the tables that an incident is about. */
import { Link } from '@tanstack/react-router'
import { dayAndClock, span } from '@/lib/time'
import { JobName } from '@/components/pipelines/job-name'
import { stateLabel, stateMark } from '@/components/activity/run-list'
import { stateOf } from '@/components/pipelines/jobs'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { ListPad } from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import type { getIncidentDetail } from '@/lib/data/api/incidents'

export function IncidentRuns({
  env,
  runs,
  zone,
}: Pick<Awaited<ReturnType<typeof getIncidentDetail>>, 'runs'> & {
  env: string
  zone: string
}) {
  if (runs.error)
    return (
      <ListPad>
        <Said tone="bad">phlo could not read the runs. {runs.error}</Said>
      </ListPad>
    )
  return (
    <>
      <DataTable
        label="Runs of its tables"
        frameless
        stacks
        rows={runs.items}
        rowKey={(run) => run.run_id}
        empty="Its tables have not run yet."
        columns={[
          {
            key: 'run',
            head: 'Run',
            className: '@max-two/page:w-full',
            title: (run) => run.run_id,
            cell: (run) => (
              <span className="flex min-w-0 items-center gap-2">
                <StateMark tone={stateMark[stateOf(run)]} />
                <Link
                  to="/runs/$runId"
                  params={{ runId: run.run_id }}
                  search={{ env }}
                  className="truncate"
                >
                  <JobName id={run.job_id} />
                </Link>
              </span>
            ),
          },
          {
            key: 'state',
            head: 'State',
            width: '96px',
            className: 'text-muted-foreground',
            cell: (run) => stateLabel[stateOf(run)],
          },
          {
            key: 'started',
            head: 'Started',
            width: '120px',
            className: 'text-muted-foreground',
            cell: (run) => dayAndClock(run.started_at ?? run.created_at, zone),
          },
          {
            key: 'took',
            head: 'Took',
            width: '80px',
            kind: 'number',
            cell: (run) =>
              run.duration_seconds === null ? '' : span(run.duration_seconds),
          },
        ]}
      />
      {runs.truncated ? (
        <ListPad>
          <Said>There are older runs too.</Said>
        </ListPad>
      ) : null}
    </>
  )
}
