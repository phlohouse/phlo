/** Edits explicitly draft metric definitions against an observed source schema. */
import * as React from 'react'
import { PlusIcon, XIcon } from 'lucide-react'
import { getMetricSource, saveMetricModel } from '@/lib/data/api/metrics'
import { ActionButton } from '@/components/phlo/action-button'
import { Input, Textarea } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Heading } from '@/components/ui/heading'
import { Said } from '@/components/ui/notice'
import { PickHeader } from '@/components/ui/split'
import { Labelled } from '@/components/ui/field'
import type {
  MetricDefinition,
  MetricModel,
  MetricSource,
} from '@/lib/data/api/metrics'

export function metricColumnKind(
  value: string | null,
): MetricDefinition['dimensions'][number]['kind'] | null {
  const token = (value ?? '').toLowerCase().split('(')[0].trim()
  if (
    [
      'int',
      'integer',
      'bigint',
      'smallint',
      'tinyint',
      'double',
      'float',
      'real',
      'decimal',
      'numeric',
      'long',
    ].includes(token)
  )
    return 'number'
  if (
    [
      'date',
      'timestamp',
      'timestamptz',
      'timestamp with time zone',
      'timestamp without time zone',
    ].includes(token)
  )
    return 'time'
  if (['bool', 'boolean'].includes(token)) return 'boolean'
  if (['string', 'varchar', 'char', 'text'].includes(token)) return 'string'
  return null
}

function initialDefinition(model?: MetricModel): MetricDefinition {
  return model
    ? {
        model_id: model.model_id,
        description: model.description,
        owner: model.owner,
        asset_id: model.asset_id,
        dimensions: model.dimensions,
        measures: model.measures,
        time_dimension: model.time_dimension,
      }
    : {
        model_id: '',
        description: '',
        owner: '',
        asset_id: '',
        dimensions: [],
        measures: [],
        time_dimension: null,
      }
}

function sourceOptions(
  sources: Array<{ id: string; relation: string | null }>,
  selected: string,
) {
  const options = sources.map((item) => ({
    value: item.id,
    label: item.relation ?? item.id,
  }))
  if (selected && !sources.some((item) => item.id === selected))
    options.unshift({ value: selected, label: `Saved source: ${selected}` })
  return [{ value: '', label: 'Choose a table' }, ...options]
}

export function MetricModelEditor({
  env,
  model,
  sources,
  onSaved,
  onCancel,
}: {
  env: string
  model?: MetricModel
  sources: Array<{ id: string; relation: string | null }>
  onSaved: (model: MetricModel) => void
  onCancel: () => void
}) {
  const [definition, setDefinition] = React.useState(() =>
    initialDefinition(model),
  )
  const [source, setSource] = React.useState<MetricSource>()
  const [sourceError, setSourceError] = React.useState<string>()
  const [error, setError] = React.useState<string>()
  const [busy, setBusy] = React.useState(false)
  React.useEffect(() => {
    if (!definition.asset_id) return
    let active = true
    setSource(undefined)
    setSourceError(undefined)
    getMetricSource({ data: { env, id: definition.asset_id } }).then(
      (next) => {
        if (active) setSource(next)
      },
      (caught) => {
        if (active)
          setSourceError(
            caught instanceof Error
              ? caught.message
              : 'Source schema unavailable.',
          )
      },
    )
    return () => {
      active = false
    }
  }, [env, definition.asset_id])
  const columns = (source?.columns ?? []).filter((column) =>
    metricColumnKind(column.type),
  )
  const patch = (value: Partial<MetricDefinition>) =>
    setDefinition((current) => ({ ...current, ...value }))
  const save = async (event: React.FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError(undefined)
    try {
      onSaved(
        await saveMetricModel({
          data: { env, definition, expected_version: model?.version ?? 0 },
        }),
      )
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : 'Could not save the draft model.',
      )
    } finally {
      setBusy(false)
    }
  }
  return (
    <form
      onSubmit={(event) => void save(event)}
      className="flex min-h-0 flex-1 flex-col overflow-auto"
    >
      <PickHeader
        title={model ? `Change ${model.model_id}` : 'A new draft'}
        actions={
          <>
            <ActionButton type="button" variant="outline" onClick={onCancel}>
              Cancel
            </ActionButton>
            <ActionButton
              operation={
                model ? 'v1_metric_model_update' : 'v1_metric_model_create'
              }
              type="submit"
              disabled={busy || !source || !definition.measures.length}
            >
              {busy ? 'Saving…' : 'Save draft model'}
            </ActionButton>
          </>
        }
      >
        Only this page uses a draft, so you can’t break anything with it.
      </PickHeader>
      <div className="grid gap-2.5 px-3 py-2">
        {error ? <Said tone="bad">{error}</Said> : null}
        <SourceRepairNotice model={model} />
        <div className="grid gap-2.5 @two/page:grid-cols-2">
          <Labelled label="Short name for addresses">
            <Input
              required
              pattern="[a-z][a-z0-9_\-]{0,62}"
              disabled={Boolean(model)}
              value={definition.model_id}
              onChange={(event) => patch({ model_id: event.target.value })}
            />
          </Labelled>
          <Labelled label="Owner">
            <Input
              required
              maxLength={160}
              value={definition.owner}
              onChange={(event) => patch({ owner: event.target.value })}
            />
          </Labelled>
        </div>
        <Labelled label="Description">
          <Textarea
            required
            maxLength={4000}
            rows={2}
            value={definition.description}
            onChange={(event) => patch({ description: event.target.value })}
          />
        </Labelled>
        <Labelled label="Built on">
          <Select
            aria-label="Built on"
            value={definition.asset_id}
            onValueChange={(asset_id) =>
              patch({
                asset_id,
                measures: [],
                dimensions: [],
                time_dimension: null,
              })
            }
            options={sourceOptions(sources, definition.asset_id)}
          />
        </Labelled>
        <p className="m-0 text-[12.5px] text-muted-foreground">
          When you choose another table, you have to choose the columns again.
          If yours is not in the list, write its name below.
        </p>
        <Labelled label="Name of the table">
          <Input
            key={definition.asset_id}
            defaultValue={definition.asset_id}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault()
                event.currentTarget.blur()
              }
            }}
            onBlur={(event) => {
              const asset_id = event.target.value.trim()
              if (asset_id !== definition.asset_id)
                patch({
                  asset_id,
                  measures: [],
                  dimensions: [],
                  time_dimension: null,
                })
            }}
          />
        </Labelled>
        {sourceError ? <Said tone="bad">{sourceError}</Said> : null}
        {definition.asset_id && !source && !sourceError ? (
          <Said>Loading source columns…</Said>
        ) : null}
        <DefinitionRows
          definition={definition}
          columns={columns}
          patch={patch}
        />
        <Labelled label="Default time dimension">
          <Select
            aria-label="Default time dimension"
            value={definition.time_dimension ?? ''}
            onValueChange={(value) => patch({ time_dimension: value || null })}
            options={[
              { value: '', label: 'None' },
              ...definition.dimensions
                .filter((dimension) => dimension.kind === 'time')
                .map((dimension) => ({
                  value: dimension.name,
                  label: dimension.name || '(name required)',
                })),
            ]}
          />
        </Labelled>
      </div>
    </form>
  )
}

function SourceRepairNotice({ model }: { model?: MetricModel }) {
  if (model?.source_status !== 'unavailable') return null
  return (
    <Said tone="warn">
      Source repair required: {model.source_reason} Choose an authorized
      replacement, then remap its columns. The saved definition is unchanged
      until you save.
    </Said>
  )
}
function DefinitionRows({
  definition,
  columns,
  patch,
}: {
  definition: MetricDefinition
  columns: MetricSource['columns']
  patch: (value: Partial<MetricDefinition>) => void
}) {
  const options = columns.map((column) => ({
    value: column.name,
    label: `${column.name} · ${column.type}`,
  }))
  return (
    <>
      <div className="grid gap-3">
        <div className="flex items-center gap-3">
          <Heading level={3}>Measures · {definition.measures.length}</Heading>
          <ActionButton
            type="button"
            variant="outline"
            size="sm"
            disabled={!columns.length || definition.measures.length >= 20}
            onClick={() =>
              patch({
                measures: [
                  ...definition.measures,
                  {
                    name: '',
                    column: columns[0].name,
                    aggregation: 'count',
                    description: '',
                  },
                ],
              })
            }
          >
            <PlusIcon />
            Add measure
          </ActionButton>
        </div>
        {definition.measures.map((measure, index) => (
          <div
            key={index}
            className="grid grid-cols-2 gap-2 @min-[40rem]/page:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_110px_32px] [&>input]:col-span-2 @min-[40rem]/page:[&>input]:col-span-1"
          >
            <Input
              aria-label={`Measure ${index + 1} name`}
              required
              pattern="[A-Za-z_][A-Za-z0-9_]{0,127}"
              placeholder="measure_name"
              value={measure.name}
              onChange={(event) =>
                patch({
                  measures: definition.measures.map((item, position) =>
                    position === index
                      ? { ...item, name: event.target.value }
                      : item,
                  ),
                })
              }
            />
            <Select
              aria-label={`Measure ${index + 1} column`}
              value={measure.column}
              options={options}
              onValueChange={(column) =>
                patch({
                  measures: definition.measures.map((item, position) =>
                    position === index ? { ...item, column } : item,
                  ),
                })
              }
            />
            <Select
              aria-label={`Measure ${index + 1} aggregation`}
              value={measure.aggregation}
              options={(
                ['count', 'count_distinct', 'sum', 'avg', 'min', 'max'] as const
              ).map((value) => ({ value, label: value }))}
              onValueChange={(aggregation) =>
                patch({
                  measures: definition.measures.map((item, position) =>
                    position === index ? { ...item, aggregation } : item,
                  ),
                })
              }
            />
            <ActionButton
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label={`Remove measure ${index + 1}`}
              onClick={() =>
                patch({
                  measures: definition.measures.filter(
                    (_, position) => position !== index,
                  ),
                })
              }
            >
              <XIcon />
            </ActionButton>
          </div>
        ))}
      </div>
      <div className="grid gap-3">
        <div className="flex items-center gap-3">
          <Heading level={3}>
            Dimensions · {definition.dimensions.length}
          </Heading>
          <ActionButton
            type="button"
            variant="outline"
            size="sm"
            disabled={!columns.length || definition.dimensions.length >= 20}
            onClick={() =>
              patch({
                dimensions: [
                  ...definition.dimensions,
                  {
                    name: columns[0].name,
                    column: columns[0].name,
                    kind: metricColumnKind(columns[0].type)!,
                    description: '',
                  },
                ],
              })
            }
          >
            <PlusIcon />
            Add dimension
          </ActionButton>
        </div>
        {definition.dimensions.map((dimension, index) => (
          <div
            key={index}
            className="grid grid-cols-2 items-center gap-2 @min-[40rem]/page:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_80px_32px] [&>input]:col-span-2 @min-[40rem]/page:[&>input]:col-span-1"
          >
            <Input
              aria-label={`Dimension ${index + 1} name`}
              required
              pattern="[A-Za-z_][A-Za-z0-9_]{0,127}"
              value={dimension.name}
              onChange={(event) =>
                patch({
                  dimensions: definition.dimensions.map((item, position) =>
                    position === index
                      ? { ...item, name: event.target.value }
                      : item,
                  ),
                  time_dimension:
                    definition.time_dimension === dimension.name
                      ? event.target.value
                      : definition.time_dimension,
                })
              }
            />
            <Select
              aria-label={`Dimension ${index + 1} column`}
              value={dimension.column}
              options={options}
              onValueChange={(column) =>
                patch({
                  dimensions: definition.dimensions.map((item, position) =>
                    position === index
                      ? {
                          ...item,
                          column,
                          kind: metricColumnKind(
                            columns.find(
                              (candidate) => candidate.name === column,
                            )!.type,
                          )!,
                        }
                      : item,
                  ),
                  time_dimension:
                    definition.time_dimension === dimension.name
                      ? null
                      : definition.time_dimension,
                })
              }
            />
            <span className="text-xs text-muted-foreground">
              {dimension.kind}
            </span>
            <ActionButton
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label={`Remove dimension ${index + 1}`}
              onClick={() =>
                patch({
                  dimensions: definition.dimensions.filter(
                    (_, position) => position !== index,
                  ),
                  time_dimension:
                    definition.time_dimension === dimension.name
                      ? null
                      : definition.time_dimension,
                })
              }
            >
              <XIcon />
            </ActionButton>
          </div>
        ))}
      </div>
    </>
  )
}
