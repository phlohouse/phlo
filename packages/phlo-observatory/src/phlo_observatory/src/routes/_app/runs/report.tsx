/**
 * Displays retained run outcomes with incomplete and unavailable evidence explicit.
 */
import { createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { Fold } from '@/components/ui/fold'
import { Labelled } from '@/components/ui/field'
import { Said } from '@/components/ui/notice'
import { Heading } from '@/components/ui/heading'
import { getRunReport } from '@/lib/data/api/run-report'
import { PageHeader } from '@/components/phlo/page'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'

export const Route = createFileRoute('/_app/runs/report')({
  validateSearch: z.object({
    project: z.string().min(1).optional().catch(undefined),
    run: z.string().min(1).optional().catch(undefined),
    attempt: z.number().int().positive().default(1).catch(1),
  }),
  loaderDeps: ({ search }) => ({
    project: search.project,
    run: search.run,
    attempt: search.attempt,
  }),
  loader: async ({ deps }) => {
    if (!deps.project || !deps.run) return { kind: 'empty' as const }
    try {
      return {
        kind: 'report' as const,
        report: await getRunReport({
          data: { project: deps.project, run: deps.run, attempt: deps.attempt },
        }),
      }
    } catch (error) {
      return {
        kind: 'unavailable' as const,
        message:
          error instanceof Error ? error.message : 'Try again in a moment.',
      }
    }
  },
  head: () => ({ meta: [{ title: 'Run report · phlo' }] }),
  component: ReportsPage,
})

function ReportsPage() {
  const data = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  return (
    <>
      <PageHeader
        title="Run report"
        crumbs={[{ label: 'Runs', to: '/runs' }]}
      />
      <div className="min-h-0 overflow-y-auto p-3 @two/page:p-4">
        <p className="text-[13px] text-muted-foreground">
          Everything phlo kept about one try of a run. The page of a run opens
          its report. To find another, fill in the names it was kept under,
          which can differ from the run’s name on the Runs page.
        </p>
        <form
          className="my-5 flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault()
            const form = new FormData(event.currentTarget)
            void navigate({
              search: (previous) => ({
                ...previous,
                project: String(form.get('project')),
                run: String(form.get('run')),
                attempt: Number(form.get('attempt')),
              }),
            })
          }}
        >
          <Labelled label="Project">
            <Input name="project" defaultValue={search.project} required />
          </Labelled>
          <Labelled label="Run">
            <Input name="run" defaultValue={search.run} required />
          </Labelled>
          <Labelled label="Try">
            <Input
              name="attempt"
              type="number"
              min={1}
              step={1}
              defaultValue={search.attempt}
              required
            />
          </Labelled>
          <Button type="submit">Open the report</Button>
        </form>
        {data.kind === 'empty' ? (
          <Said>Fill in the three names above to open a report.</Said>
        ) : null}
        {data.kind === 'unavailable' ? (
          <Said tone="bad" data-check="report-unavailable">
            The report could not be read. {data.message}
          </Said>
        ) : null}
        {data.kind === 'report' ? (
          <>
            <Heading level={2} size="page" data-check="report-name">
              {data.report.project_id} / {data.report.run_id} / try{' '}
              {data.report.attempt}
            </Heading>
            <p>
              How it ended:{' '}
              <span data-check="report-outcome">
                {data.report.terminal_outcome?.status ?? 'not known'}
              </span>
              . What was kept:{' '}
              {data.report.lifecycle.run?.evidence_completeness ?? 'not known'}.
            </p>
            {data.report.gaps.length ? (
              <section aria-label="What is missing">
                <Heading level={3}>What is missing</Heading>
                <ul>
                  {data.report.gaps.map((gap, index) => (
                    <li key={index}>
                      {gap.field} · {gap.status}: {gap.reason}
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
            {Object.entries(data.report)
              .filter(
                ([key]) =>
                  ![
                    'project_id',
                    'run_id',
                    'attempt',
                    'schema_version',
                    'gaps',
                  ].includes(key),
              )
              .map(([key, value]) => (
                <Fold
                  key={key}
                  title={key.replaceAll('_', ' ')}
                  framed
                  className="my-3"
                >
                  <pre className="overflow-x-auto text-xs">
                    {JSON.stringify(value, null, 2)}
                  </pre>
                </Fold>
              ))}
          </>
        ) : null}
      </div>
    </>
  )
}
