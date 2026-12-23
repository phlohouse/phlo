/**
 * Renders project-governed Dataset inventory and explicit unavailable evidence.
 */
import { createFileRoute } from '@tanstack/react-router'
import { FactGrid } from '@/components/ui/facts'
import { Said } from '@/components/ui/notice'
import { Heading } from '@/components/ui/heading'
import { getDatasetInventory } from '@/lib/data/api/datasets'
import { PageHeader } from '@/components/phlo/page'

export const Route = createFileRoute('/_app/datasets')({
  loader: async () => {
    try {
      return { kind: 'inventory' as const, data: await getDatasetInventory() }
    } catch (error) {
      return {
        kind: 'unavailable' as const,
        message:
          error instanceof Error
            ? error.message
            : 'Dataset authority unavailable.',
      }
    }
  },
  head: () => ({ meta: [{ title: 'Governed Datasets · phlo' }] }),
  component: DatasetsPage,
})

function DatasetsPage() {
  const result = Route.useLoaderData()
  return (
    <>
      <PageHeader
        title="Governed Datasets"
        crumbs={[{ label: 'Tables', to: '/assets' }]}
      />
      <div className="min-h-0 overflow-y-auto p-4 lg:p-7">
        <p className="text-sm text-muted-foreground">
          Project-scoped declarations and canonical core Dataset authority. The
          environment selector does not remap governance state. Materialisation
          does not establish publication. Stored candidates outside the
          declaration inventory are not listed here.
        </p>
        {result.kind === 'unavailable' ? (
          <Said tone="bad">Inventory unavailable. {result.message}</Said>
        ) : (
          <>
            {!result.data.items.length ? (
              <p>No governed Dataset declarations.</p>
            ) : null}
            {result.data.truncated ? (
              <Said tone="info">
                Only the first 500 declarations are displayed.
              </Said>
            ) : null}
            <div className="grid gap-4 lg:grid-cols-2">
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
                      ['Owner', dataset.owner ?? 'Not recorded'],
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
                  <ul className="text-sm">
                    {dataset.readiness.reasons.map((reason) => (
                      <li key={reason}>{reason}</li>
                    ))}
                  </ul>
                  <details>
                    <summary className="cursor-pointer text-sm">
                      Canonical controls and evidence
                    </summary>
                    <pre className="overflow-x-auto text-xs">
                      {JSON.stringify(dataset, null, 2)}
                    </pre>
                  </details>
                </article>
              ))}
            </div>
          </>
        )}
      </div>
    </>
  )
}
