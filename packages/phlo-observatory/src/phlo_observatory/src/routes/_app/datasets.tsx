/**
 * Renders project-governed Dataset inventory and explicit unavailable evidence.
 */
import { createFileRoute } from '@tanstack/react-router'
import { Fold } from '@/components/ui/fold'
import { FactGrid } from '@/components/ui/facts'
import { Said } from '@/components/ui/notice'
import { Heading } from '@/components/ui/heading'
import { getDatasetInventory } from '@/lib/data/api/datasets'
import { PageHeader } from '@/components/phlo/page'
import { TableOwner } from '@/components/assets/table-owner'

export const Route = createFileRoute('/_app/datasets')({
  loader: async () => {
    try {
      return { kind: 'inventory' as const, data: await getDatasetInventory() }
    } catch (error) {
      return {
        kind: 'unavailable' as const,
        message:
          error instanceof Error ? error.message : 'Try again in a moment.',
      }
    }
  },
  head: () => ({ meta: [{ title: 'Datasets · phlo' }] }),
  component: DatasetsPage,
})

function DatasetsPage() {
  const result = Route.useLoaderData()
  const { env } = Route.useSearch()
  return (
    <>
      <PageHeader
        title="Datasets"
        crumbs={[{ label: 'Tables', to: '/assets' }]}
      />
      <div className="min-h-0 overflow-y-auto p-3 @two/page:p-4">
        <p className="text-[13px] text-muted-foreground">
          The datasets your project declares, and whether each one is approved
          and published. This is the same in every environment. Loading a table
          does not publish it.
        </p>
        {result.kind === 'unavailable' ? (
          <Said tone="bad">
            The datasets could not be read. {result.message}
          </Said>
        ) : (
          <>
            {!result.data.items.length ? (
              <Said>This project declares no datasets.</Said>
            ) : null}
            {result.data.truncated ? (
              <Said tone="info">These are the first 500.</Said>
            ) : null}
            <div className="grid gap-4 @two/page:grid-cols-2">
              {result.data.items.map((dataset) => (
                <article
                  key={dataset.dataset_id}
                  className="min-w-0 rounded border border-line p-4"
                >
                  <Heading level={2} code>
                    {dataset.dataset_id}
                  </Heading>
                  <FactGrid
                    items={[
                      [
                        'Owner',
                        dataset.asset_id ? (
                          <TableOwner
                            key="owner"
                            env={env}
                            table={dataset.asset_id}
                            owner={dataset.owner}
                          />
                        ) : (
                          (dataset.owner ?? 'Not recorded')
                        ),
                      ],
                      [
                        'Publication state',
                        dataset.publication_state ?? 'Not recorded',
                      ],
                      [
                        'Workflow / approval',
                        <>
                          {dataset.workflow_state ?? 'Not recorded'}/{' '}
                          {dataset.approval_state ?? 'Not recorded'}
                        </>,
                      ],
                      [
                        'Classifications',
                        dataset.classifications.join(', ') || 'Not declared',
                      ],
                      [
                        <>Readiness for {dataset.readiness.action}</>,
                        dataset.readiness.ready ? 'Ready' : 'Blocked',
                      ],
                    ]}
                  />
                  <ul className="text-[13px]">
                    {dataset.readiness.reasons.map((reason) => (
                      <li key={reason}>{reason}</li>
                    ))}
                  </ul>
                  <Fold title="Canonical controls and evidence">
                    <pre className="overflow-x-auto text-xs">
                      {JSON.stringify(dataset, null, 2)}
                    </pre>
                  </Fold>
                </article>
              ))}
            </div>
          </>
        )}
      </div>
    </>
  )
}
