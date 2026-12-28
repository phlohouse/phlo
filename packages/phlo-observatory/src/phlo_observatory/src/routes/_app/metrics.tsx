/** The metrics the project defines in semantic/*.yml, and drafts of new ones. */
import * as React from 'react'
import { createFileRoute, useNavigate, useRouter } from '@tanstack/react-router'
import { PlusIcon, SigmaIcon, SparklesIcon } from 'lucide-react'
import { z } from 'zod'
import { addMetrics } from '@/lib/data/api/assistant'
import { getMetricModel, getMetricsWorkspace } from '@/lib/data/api/metrics'
import { getSemanticCatalog } from '@/lib/data/api/semantic'
import { useAssistant } from '@/components/ask/assistant'
import { MetricWords } from '@/components/ask/metric-words'
import { SuggestedMetrics } from '@/components/ask/suggested-metrics'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button } from '@/components/ui/button'
import { SemanticLayerView } from '@/components/metrics/semantic-layer'
import { DraftLifecycleActions } from '@/components/phlo/draft-lifecycle'
import { MetricModelEditor } from '@/components/metrics/model-editor'
import { MetricModelPreview } from '@/components/metrics/model-preview'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton, RouteError } from '@/components/phlo/states'
import { Mono } from '@/components/phlo/status'
import { ActionButton } from '@/components/phlo/action-button'
import { DataTable } from '@/components/ui/table'
import { FactStrip } from '@/components/ui/facts'
import {
  Block,
  ListPad,
  PickHeader,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { dayAndClock, useTimeZone } from '@/lib/time'
import { errorWords, listed, sentence } from '@/lib/words'
import { projectParts } from '@/lib/metric-parts'
import { Said } from '@/components/ui/notice'
import { CheckLine } from '@/components/ui/checkbox'
import { SearchInput } from '@/components/ui/input'
import { Segmented } from '@/components/ui/toggle-group'
import type { Steps } from '@/components/activity/cause'
import type { SemanticCatalog } from '@/lib/data/api/semantic'
import type { MetricModel } from '@/lib/data/api/metrics'

export const Route = createFileRoute('/_app/metrics')({
  validateSearch: z.object({
    model: z.string().optional().catch(undefined),
    archived: z.boolean().default(false).catch(false),
    view: z.enum(['semantic', 'drafts']).optional().catch(undefined),
    /** What is open beside the metrics, also after a reload or the way back. */
    beside: z.enum(['suggested', 'words']).optional().catch(undefined),
    /** The answer with suggestions that is open there. */
    answer: z.string().max(64).optional().catch(undefined),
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
              : 'phlo could not read the metrics.',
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
  React.useEffect(() => {
    setModels(data.items)
    setEditor(null)
  }, [data])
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
        sources={data.sources}
        switcher={switcher}
        onNew={() => {
          setEditor('new')
          void navigate({
            search: (previous) => ({
              ...previous,
              view: 'drafts',
              model: undefined,
            }),
          })
        }}
      />
    )
  return (
    <>
      <PageHeader
        title="Metrics"
        views={switcher}
        actions={
          <ActionButton
            operation="v1_metric_model_create"
            onClick={() => setEditor('new')}
          >
            <PlusIcon /> New draft
          </ActionButton>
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
        <Drafts
          env={data.env}
          models={models}
          picked={selected}
          other={data.selected_model ?? undefined}
          archived={archived}
          onArchived={(on) =>
            void navigate({
              search: (previous) => ({ ...previous, archived: on }),
            })
          }
          onPick={select}
          onEdit={setEditor}
          onChanged={() => void router.invalidate()}
          onReclaimed={(id) => {
            setModels((items) => items.filter((item) => item.model_id !== id))
            select(undefined)
          }}
        />
      )}
    </>
  )
}

function Drafts({
  env,
  models,
  picked,
  other,
  archived,
  onArchived,
  onPick,
  ...changes
}: {
  env: string
  models: Array<MetricModel>
  picked?: string
  /** What the address asks for, when it is not in the list. */
  other?: MetricModel
  archived: boolean
  onArchived: (on: boolean) => void
  onPick: (id: string | undefined) => void
  onEdit: (model: MetricModel) => void
  onChanged: () => void
  onReclaimed: (id: string) => void
}) {
  const [query, setQuery] = React.useState('')
  const found = models.filter((model) =>
    [model.model_id, model.description, ...model.measures.map((m) => m.name)]
      .join(' ')
      .toLowerCase()
      .includes(query.toLowerCase()),
  )
  const picking = usePicked(found, (model) => model.model_id, picked, onPick)
  const model =
    picking.row ??
    models.find(({ model_id }) => model_id === picked) ??
    (picked ? other : undefined)
  return (
    <Split
      name="metrics"
      picked={picked !== undefined}
      list={
        <>
          <ListPad className="flex items-center gap-3 border-b border-line py-1.5">
            <SearchInput
              aria-label="Find a metric"
              placeholder="Find a metric"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              className="min-w-0 flex-1"
            />
            <CheckLine checked={archived} onCheckedChange={onArchived}>
              Show archived ones too
            </CheckLine>
          </ListPad>
          <PickLines label="Drafts">
            {found.map((item) => (
              <PickLine
                key={item.model_id}
                mark={
                  <SigmaIcon
                    aria-hidden
                    className="size-3.5 text-muted-foreground"
                  />
                }
                title={item.model_id}
                when={item.status === 'archived' ? 'Archived' : undefined}
                picked={item.model_id === picking.id}
                onPick={() => onPick(item.model_id)}
              >
                {listed(item.measures.map((measure) => measure.name))}, from{' '}
                {item.relation}
              </PickLine>
            ))}
          </PickLines>
          <Said className="px-3 py-2">
            {models.length
              ? found.length
                ? 'Only this page uses a draft. Add it to the project, and everything can use it.'
                : 'No draft has that in it.'
              : 'There are no drafts yet. A draft lets you try a metric before you add it to the project.'}
          </Said>
        </>
      }
      detail={
        model ? (
          <DraftPane
            key={`${env}:${model.model_id}:${model.version}`}
            env={env}
            model={model}
            previous={picking.previous}
            next={picking.next}
            onBack={() => onPick(undefined)}
            {...changes}
          />
        ) : undefined
      }
    />
  )
}

function DraftPane({
  env,
  model,
  onEdit,
  onChanged,
  onReclaimed,
  ...steps
}: Steps & {
  env: string
  model: MetricModel
  onEdit: (model: MetricModel) => void
  onChanged: () => void
  onReclaimed: (id: string) => void
}) {
  const zone = useTimeZone()
  const navigate = useNavigate()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const add = async () => {
    setBusy(true)
    setError(null)
    try {
      const { id } = await addMetrics({
        data: { env, asset_id: model.asset_id, ...projectParts(model) },
      })
      await navigate({
        to: '/changes/$changeId',
        params: { changeId: id },
        search: { env },
      })
    } catch (reason) {
      setError(errorWords(reason))
      setBusy(false)
    }
  }
  return (
    <>
      <PickHeader
        title={model.model_id}
        code
        {...steps}
        actions={
          <>
            {model.status === 'draft' ? (
              <>
                <ActionButton
                  operation="v1_metric_model_update"
                  variant="outline"
                  onClick={() => onEdit(model)}
                >
                  Edit
                </ActionButton>
                <ActionButton
                  operation="v1_semantic_metrics_add"
                  disabled={busy}
                  onClick={() => void add()}
                >
                  {busy ? 'Adding…' : 'Add to the project'}
                </ActionButton>
              </>
            ) : null}
            <DraftLifecycleActions
              kind="metric"
              env={env}
              id={model.model_id}
              version={model.version}
              status={model.status}
              onChanged={onChanged}
              onReclaimed={() => onReclaimed(model.model_id)}
            />
          </>
        }
      >
        {model.description}
      </PickHeader>
      <Said tone="bad" className="px-3 py-2">
        {error}
      </Said>
      <FactStrip
        items={[
          [
            'Made from',
            <Mono key="relation" className="text-[12.5px]">
              {model.relation}
            </Mono>,
          ],
          ['Owner', model.owner],
          ['Dates come from', model.time_dimension ?? 'No column'],
          ['Changed', dayAndClock(model.updated_at, zone)],
        ]}
      />
      <Block title="Its metrics" flush>
        <DataTable
          label="Its metrics"
          frameless
          rows={model.measures}
          rowKey={(measure) => measure.name}
          columns={[
            {
              key: 'metric',
              head: 'Metric',
              kind: 'code',
              cell: (measure) => measure.name,
            },
            {
              key: 'calculation',
              head: 'Is',
              kind: 'code',
              className: 'text-muted-foreground',
              cell: (measure) => `${measure.aggregation}(${measure.column})`,
            },
            {
              key: 'about',
              head: 'About it',
              phone: 'hide',
              className: 'text-muted-foreground',
              title: (measure) => measure.description,
              cell: (measure) => measure.description,
            },
          ]}
        />
      </Block>
      {model.dimensions.length ? (
        <Block title="What you can split them by" flush>
          <DataTable
            label="What you can split them by"
            frameless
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
                className: 'text-muted-foreground',
                cell: (dimension) => dimension.column,
              },
              {
                key: 'kind',
                head: 'Kind',
                className: 'text-muted-foreground',
                cell: (dimension) => sentence(dimension.kind),
              },
            ]}
          />
        </Block>
      ) : null}
      {model.status === 'archived' ? (
        <ListPad>
          <Said>This draft is archived. Restore it to edit or try it.</Said>
        </ListPad>
      ) : (
        <MetricModelPreview model={model} env={env} />
      )}
    </>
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
      aria-label="Which metrics"
      value={semantic ? 'semantic' : 'drafts'}
      onValueChange={onSelect}
      options={[
        { value: 'semantic', label: 'In the project' },
        { value: 'drafts', label: 'Drafts' },
      ]}
    />
  )
}

function SemanticPage({
  semantic,
  env,
  sources,
  switcher,
  onNew,
}: {
  semantic: SemanticState
  env: string
  sources: Array<{ id: string; relation: string | null }>
  switcher: React.ReactNode
  onNew: () => void
}) {
  const { ready } = useAssistant()
  const suggests =
    useActionPermission('v1_semantic_metrics_add').allowed && ready
  const { beside, answer } = Route.useSearch()
  const navigate = Route.useNavigate()
  const show = (what?: 'suggested' | 'words', id?: string) =>
    void navigate({
      search: (previous) => ({ ...previous, beside: what, answer: id }),
    })
  const { catalog } = semantic
  const close = () => show()
  const shown =
    beside === 'suggested' && suggests ? (
      <SuggestedMetrics
        sources={sources}
        shown={answer}
        onShow={(id) => show('suggested', id)}
        onClose={close}
      />
    ) : beside === 'words' && catalog ? (
      <MetricWords env={env} catalog={catalog} onClose={close} />
    ) : null
  return (
    <>
      <PageHeader
        title="Metrics"
        views={switcher}
        actions={
          semantic.error ? null : (
            <>
              {catalog?.configured ? (
                <Button
                  variant="outline"
                  aria-pressed={beside === 'words'}
                  onClick={() => show('words')}
                >
                  Descriptions
                </Button>
              ) : null}
              {suggests ? (
                <Button
                  variant="outline"
                  aria-pressed={beside === 'suggested'}
                  onClick={() => show('suggested')}
                >
                  <SparklesIcon /> Suggest metrics
                </Button>
              ) : null}
            </>
          )
        }
      />
      {semantic.error ? (
        <Said tone="bad" className="px-3 py-2">
          {semantic.error}
        </Said>
      ) : catalog?.configured ? (
        <SemanticLayerView key={env} catalog={catalog} env={env}>
          {shown}
        </SemanticLayerView>
      ) : (
        (shown ?? (
          <EmptyState title="There are no metrics yet" className="m-3">
            <p className="m-0 mb-3">
              Try one as a draft, and add it to the project when it is right.
              This page, the Query page, notebooks and BI tools then all count
              it the same way.
            </p>
            <ActionButton operation="v1_metric_model_create" onClick={onNew}>
              <PlusIcon /> Make a metric
            </ActionButton>
          </EmptyState>
        ))
      )}
    </>
  )
}
