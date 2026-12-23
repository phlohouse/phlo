/** The project's semantic layer (semantic/*.yml) and persisted draft metric definitions. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { PlusIcon } from 'lucide-react'
import { z } from 'zod'
import { getMetricModel, getMetricsWorkspace } from '@/lib/data/api/metrics'
import { getSemanticCatalog } from '@/lib/data/api/semantic'
import { SemanticLayerView } from '@/components/metrics/semantic-layer'
import { DraftLifecycleActions } from '@/components/phlo/draft-lifecycle'
import { MetricModelEditor } from '@/components/metrics/model-editor'
import { MetricModelPreview } from '@/components/metrics/model-preview'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton, RouteError } from '@/components/phlo/states'
import { Badge } from '@/components/ui/badge'
import { ActionButton } from '@/components/phlo/action-button'
import { DataTable } from '@/components/ui/table'
import { SideList } from '@/components/ui/side'
import { Heading } from '@/components/ui/heading'
import { Said } from '@/components/ui/notice'
import { Button } from '@/components/ui/button'
import { CheckLine } from '@/components/ui/checkbox'
import { SearchInput } from '@/components/ui/input'
import { Segmented } from '@/components/ui/toggle-group'
import type { SemanticCatalog } from '@/lib/data/api/semantic'
import type { MetricModel } from '@/lib/data/api/metrics'

export const Route = createFileRoute('/_app/metrics')({
  validateSearch: z.object({
    model: z.string().optional(),
    archived: z.boolean().default(false),
    view: z.enum(['semantic', 'drafts']).optional(),
  }),
  loaderDeps: ({ search }) => ({
    env: search.env,
    model: search.model,
    include_archived: search.archived,
  }),
  loader: async ({ deps }) => {
    const [workspace, semantic] = await Promise.all([
      getMetricsWorkspace({ data: deps }),
      getSemanticCatalog({ data: { env: deps.env } }).then(
        (catalog): SemanticState => ({ catalog }),
        (error: unknown): SemanticState => ({
          error:
            error instanceof Error
              ? error.message
              : 'The semantic layer could not be read.',
        }),
      ),
    ])
    return {
      ...workspace,
      semantic,
      selected_model: deps.model
        ? await getMetricModel({ data: { env: deps.env, id: deps.model } })
        : null,
    }
  },
  head: () => ({ meta: [{ title: 'Metrics · phlo' }] }),
  pendingComponent: PageSkeleton,
  errorComponent: RouteError,
  component: MetricsPage,
})

function MetricsPage() {
  const data = Route.useLoaderData()
  const { model: selected, archived, view } = Route.useSearch()
  const router = useRouter()
  const navigate = Route.useNavigate()
  const [models, setModels] = React.useState(data.items)
  const [editor, setEditor] = React.useState<MetricModel | 'new' | null>(null)
  const [query, setQuery] = React.useState('')
  React.useEffect(() => {
    setModels(data.items)
    setEditor(null)
  }, [data])
  const model =
    models.find((item) => item.model_id === selected) ?? data.selected_model
  const select = (id: string | undefined) =>
    void navigate({ search: (previous) => ({ ...previous, model: id }) })
  const saved = (next: MetricModel) => {
    setModels((items) => [
      ...items.filter((item) => item.model_id !== next.model_id),
      next,
    ])
    setEditor(null)
    select(next.model_id)
  }
  const count = models.reduce((total, item) => total + item.measures.length, 0)
  const showSemantic = showsSemantic(view, data.semantic, selected)
  const switcher = (
    <MetricsViewSwitch
      semantic={showSemantic}
      onSelect={(key) =>
        void navigate({
          search: (previous) => ({ ...previous, view: key, model: undefined }),
        })
      }
    />
  )
  if (showSemantic)
    return (
      <SemanticPage
        semantic={data.semantic}
        env={data.env}
        switcher={switcher}
      />
    )
  return (
    <>
      <PageHeader
        title={model ? model.model_id : 'Metrics'}
        crumbs={model ? [{ label: 'Metrics', to: '/metrics' }] : undefined}
        meta={
          model
            ? `${model.status} v${model.version} · ${model.nessie_ref} · ${model.owner}`
            : 'Business definitions over observed lakehouse assets'
        }
        actions={
          <>
            {switcher}
            {model && model.status === 'draft' ? (
              <ActionButton
                operation="v1_metric_model_update"
                variant="outline"
                onClick={() => setEditor(model)}
              >
                Edit draft
              </ActionButton>
            ) : null}
            {model ? (
              <DraftLifecycleActions
                key={`${model.model_id}:${model.version}`}
                kind="metric"
                env={data.env}
                id={model.model_id}
                version={model.version}
                status={model.status}
                onChanged={() => void router.invalidate()}
                onReclaimed={() => {
                  setModels((items) =>
                    items.filter((item) => item.model_id !== model.model_id),
                  )
                  select(undefined)
                }}
              />
            ) : null}
            <ActionButton
              operation="v1_metric_model_create"
              onClick={() => setEditor('new')}
            >
              <PlusIcon />
              New model
            </ActionButton>
          </>
        }
      />
      {editor ? (
        <MetricModelEditor
          key={`${data.env}:${editor === 'new' ? 'new' : editor.model_id}`}
          env={data.env}
          model={editor === 'new' ? undefined : editor}
          sources={data.sources}
          onSaved={saved}
          onCancel={() => setEditor(null)}
        />
      ) : (
        <div className="flex min-h-0 flex-1 flex-col overflow-auto lg:flex-row lg:overflow-hidden">
          <SideList aria-label="Metric models" className="lg:w-[280px]">
            <CheckLine
              checked={archived}
              onCheckedChange={(on) =>
                void navigate({
                  search: (previous) => ({
                    ...previous,
                    archived: on,
                  }),
                })
              }
              className="mb-3 px-2"
            >
              Include archived definitions
            </CheckLine>
            <div className="mb-2 flex items-center justify-between px-2 text-xs text-muted-foreground">
              <span>Models · {models.length}</span>
              <Button variant="link" onClick={() => select(undefined)}>
                All metrics · {count}
              </Button>
            </div>
            {models.map((item) => (
              <Button
                variant="item"
                key={item.model_id}
                aria-pressed={item.model_id === selected}
                onClick={() => select(item.model_id)}
                className="mb-1 grid gap-1.5 p-2.5"
              >
                <span className="flex items-center gap-2">
                  <span className="min-w-0 flex-1 truncate font-mono text-[13px]">
                    {item.model_id}
                  </span>
                  <Badge variant="neutral">
                    {item.status === 'archived' ? 'Archived' : 'Draft'}
                  </Badge>
                </span>
                <span className="line-clamp-2 text-xs text-muted-foreground">
                  {item.description}
                </span>
                <span className="truncate font-mono text-[11px] text-muted-foreground">
                  {item.relation} · {item.measures.length} measures
                </span>
              </Button>
            ))}
            {!models.length ? (
              <p className="px-2 text-sm text-muted-foreground">
                No draft models yet. Create a model from an observed asset.
              </p>
            ) : null}
            <p className="m-2 mt-5 border-t border-line pt-3 text-xs text-muted-foreground">
              Stored draft definitions. No semantic provider is published by
              this editor.
            </p>
            {data.sources_truncated ? (
              <p className="m-2 text-xs text-muted-foreground">
                Source picker shows the first100 assets.
              </p>
            ) : null}
          </SideList>
          {model ? (
            <MetricDefinitionView
              key={`${data.env}:${model.model_id}:${model.version}`}
              model={model}
              env={data.env}
            />
          ) : (
            <section
              aria-label="All metrics"
              className="flex min-h-0 min-w-0 flex-1 flex-col overflow-auto"
            >
              <div className="flex flex-wrap items-center gap-3 border-b border-line p-4">
                <span className="text-sm">All metrics · {count}</span>
                <SearchInput
                  aria-label="Find a metric"
                  placeholder="Find a metric or model"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  className="ml-auto"
                />
              </div>
              <div className="p-5">
                <p className="mb-4 mt-0 text-xs text-muted-foreground">
                  Draft definitions only. Verification, Ask usage and publishing
                  are not available.
                </p>
                <MetricTable models={models} query={query} select={select} />
              </div>
            </section>
          )}
        </div>
      )}
    </>
  )
}

function MetricTable({
  models,
  query,
  select,
}: {
  models: Array<MetricModel>
  query: string
  select: (id: string) => void
}) {
  const rows = models
    .flatMap((model) => model.measures.map((measure) => ({ model, measure })))
    .filter(({ model, measure }) =>
      `${model.model_id} ${measure.name} ${measure.description}`
        .toLowerCase()
        .includes(query.toLowerCase()),
    )
  return (
    <DataTable
      label="Metric definitions"
      rows={rows}
      rowKey={({ model, measure }) => `${model.model_id}:${measure.name}`}
      empty="No metrics match this search."
      columns={[
        {
          key: 'metric',
          head: 'Metric',
          kind: 'code',
          cell: ({ model, measure }) => (
            <Button
              variant="link"
              className="font-mono text-[12.5px]"
              onClick={() => select(model.model_id)}
            >
              {measure.name}
            </Button>
          ),
        },
        {
          key: 'calculation',
          head: 'Calculated as',
          kind: 'code',
          className: 'text-muted-foreground',
          cell: ({ measure }) => `${measure.aggregation}(${measure.column})`,
        },
        {
          key: 'model',
          head: 'Model',
          kind: 'code',
          cell: ({ model }) => model.model_id,
        },
        { key: 'owner', head: 'Owner', cell: ({ model }) => model.owner },
      ]}
    />
  )
}

function MetricDefinitionView({
  model,
  env,
}: {
  model: MetricModel
  env: string
}) {
  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-auto xl:flex-row">
      <section aria-label="Model definition" className="min-w-0 flex-1 p-5">
        <p className="mb-5 mt-0 text-sm leading-relaxed text-text-2">
          {model.description}
        </p>
        <div className="mb-6 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span>Built on</span>
          <span className="rounded-lg border border-line bg-raised px-3 py-2 font-mono text-text-2">
            {model.relation}
          </span>
          <Badge variant="neutral">
            {model.status} v{model.version}
          </Badge>
        </div>
        <Heading level={2} className="mb-3">
          Measures · {model.measures.length}
        </Heading>
        <MetricTable models={[model]} query="" select={() => undefined} />
        <Heading level={2} className="mb-3 mt-6">
          Dimensions · {model.dimensions.length}
        </Heading>
        <DataTable
          label="Dimensions"
          rows={model.dimensions}
          rowKey={(dimension) => dimension.name}
          columns={[
            {
              key: 'name',
              head: 'Name',
              kind: 'code',
              cell: (dimension) => dimension.name,
            },
            {
              key: 'column',
              head: 'Column',
              kind: 'code',
              cell: (dimension) => dimension.column,
            },
            {
              key: 'kind',
              head: 'Kind',
              cell: (dimension) => dimension.kind,
            },
          ]}
        />
        <p className="mt-4 text-xs text-muted-foreground">
          Default time dimension: {model.time_dimension ?? 'None'}. Updated{' '}
          {new Date(model.updated_at).toLocaleString()}.
        </p>
        <details className="mt-5">
          <summary className="cursor-pointer text-xs text-link">
            Definition JSON
          </summary>
          <pre className="overflow-auto rounded-lg bg-background p-4 font-mono text-xs">
            {JSON.stringify(model, null, 2)}
          </pre>
        </details>
      </section>
      {model.status === 'archived' ? (
        <aside className="p-5 text-sm text-muted-foreground">
          Archived definition retained for review and export. Restore it before
          editing or running a preview. No historical revision snapshots or
          publication are implied.
        </aside>
      ) : (
        <MetricModelPreview model={model} env={env} />
      )}
    </div>
  )
}

type SemanticState = { catalog?: SemanticCatalog; error?: string }

/** The semantic layer is the default view once the project has one. */
function showsSemantic(
  view: 'semantic' | 'drafts' | undefined,
  semantic: SemanticState,
  selected: string | undefined,
): boolean {
  if (view) return view === 'semantic'
  return Boolean(semantic.catalog?.configured || semantic.error) && !selected
}

function MetricsViewSwitch({
  semantic,
  onSelect,
}: {
  semantic: boolean
  onSelect: (view: 'semantic' | 'drafts') => void
}) {
  return (
    <Segmented
      aria-label="Metric sources"
      value={semantic ? 'semantic' : 'drafts'}
      onValueChange={onSelect}
      options={[
        { value: 'semantic', label: 'Semantic layer' },
        { value: 'drafts', label: 'Drafts' },
      ]}
    />
  )
}

function SemanticPage({
  semantic,
  env,
  switcher,
}: {
  semantic: SemanticState
  env: string
  switcher: React.ReactNode
}) {
  return (
    <>
      <PageHeader
        title="Metrics"
        meta="Metrics and dimensions defined once in semantic/*.yml"
        actions={switcher}
      />
      {semantic.error ? (
        <Said tone="bad" className="m-5">
          {semantic.error}
        </Said>
      ) : semantic.catalog?.configured ? (
        <SemanticLayerView key={env} catalog={semantic.catalog} env={env} />
      ) : (
        <p className="m-5 max-w-2xl text-sm text-muted-foreground">
          This project has no semantic layer yet. Define semantic models and
          metrics in <code>semantic/*.yml</code> in the project; the phlo API,
          the Query page, notebooks and BI tools then compute them the same way.
        </p>
      )}
    </>
  )
}
