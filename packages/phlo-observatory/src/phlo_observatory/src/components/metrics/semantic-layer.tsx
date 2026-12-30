/** Explore the project's semantic layer: pick metrics, group by dimensions, run. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { runSemanticQuery } from '@/lib/data/api/semantic'
import { ResultsGrid } from '@/components/query/result-views'
import { ActionButton } from '@/components/phlo/action-button'
import { useActionPermission } from '@/components/phlo/action-availability'
import { useDomains } from '@/components/phlo/domain'
import { Line, Lines, ListStrip } from '@/components/ui/split'
import { NO_DOMAIN } from '@/lib/domains'
import { counted } from '@/lib/words'
import { cn } from '@/lib/utils'
import { SideList } from '@/components/ui/side'
import { Said } from '@/components/ui/notice'
import { CheckLine } from '@/components/ui/checkbox'
import { Select } from '@/components/ui/select'
import { Input, Textarea } from '@/components/ui/input'
import { Labelled } from '@/components/ui/field'
import { Fold } from '@/components/ui/fold'
import { IfPage } from '@/components/phlo/if-page'
import type { SemanticCatalog, SemanticResult } from '@/lib/data/api/semantic'

const GRAINS = ['', 'day', 'week', 'month', 'quarter', 'year'] as const

/** The dimensions every selected metric can be grouped by. */
export function sharedDimensions(
  catalog: SemanticCatalog,
  metrics: Array<string>,
): Array<string> {
  if (!metrics.length) return catalog.dimensions.map((item) => item.name)
  const lists = catalog.metrics
    .filter((metric) => metrics.includes(metric.name))
    .map((metric) => metric.dimensions)
  return catalog.dimensions
    .map((item) => item.name)
    .filter((name) => lists.every((list) => list.includes(name)))
}

/** The semantic SELECT that asks the same question in the Query page. */
export function semanticSql(
  metrics: Array<string>,
  groups: Array<string>,
  where: Array<string>,
  order: string,
  limit: number,
): string {
  const items = [...groups, ...metrics]
  let sql = `SELECT ${items.join(', ')}\nFROM semantic.metrics`
  if (where.length)
    sql += `\nWHERE ${where.map((item) => `(${item})`).join(' AND ')}`
  if (order)
    sql += `\nORDER BY ${order.replace(/^-/, '')}${order.startsWith('-') ? ' DESC' : ''}`
  return `${sql}\nLIMIT ${limit}`
}

export function SemanticLayerView({
  catalog,
  env,
  children,
}: {
  catalog: SemanticCatalog
  env: string
  /** Shown beside the metrics, instead of the form that runs them. */
  children?: React.ReactNode
}) {
  const [metrics, setMetrics] = React.useState<Array<string>>(
    catalog.metrics.slice(0, 1).map((metric) => metric.name),
  )
  const [groups, setGroups] = React.useState<Array<string>>([])
  const [grains, setGrains] = React.useState<Record<string, string>>({})
  const [filters, setFilters] = React.useState('')
  const [order, setOrder] = React.useState('')
  const [limit, setLimit] = React.useState(100)
  const [result, setResult] = React.useState<SemanticResult>()
  const [error, setError] = React.useState<string>()
  const [busy, setBusy] = React.useState(false)
  const permission = useActionPermission('v1_semantic_query')
  const placed = useDomains(
    catalog.metrics,
    ({ domain }) => domain ?? NO_DOMAIN,
    { noun: 'metric' },
  )
  const usable = sharedDimensions(catalog, metrics)
  const kinds = Object.fromEntries(
    catalog.dimensions.map((item) => [item.name, item]),
  )
  const chosen = groups
    .filter((name) => usable.includes(name))
    .map((name) => (grains[name] ? `${name}__${grains[name]}` : name))
  const where = filters
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
  const outputs = [...chosen, ...metrics]
  const orderBy = outputs.includes(order.replace(/^-/, '')) ? order : ''

  const run = async () => {
    setBusy(true)
    setError(undefined)
    try {
      setResult(
        await runSemanticQuery({
          data: {
            env,
            metrics,
            dimensions: chosen,
            where,
            order_by: orderBy ? [orderBy] : [],
            limit,
          },
        }),
      )
    } catch (caught) {
      setResult(undefined)
      setError(caught instanceof Error ? caught.message : 'That did not work.')
    } finally {
      setBusy(false)
    }
  }
  const toggle = (
    list: Array<string>,
    set: (next: Array<string>) => void,
    name: string,
  ) =>
    set(
      list.includes(name)
        ? list.filter((item) => item !== name)
        : [...list, name],
    )

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-auto @two/page:flex-row @two/page:overflow-hidden">
      <SideList
        name="metrics"
        usual={320}
        aria-label="Metrics"
        className="flex flex-col p-0"
      >
        <ListStrip title="Metrics">{catalog.metrics.length}</ListStrip>
        {placed.groups.map(({ key, title, rows }) => (
          <React.Fragment key={key}>
            {title ? (
              <div className="border-b border-line-soft bg-soft px-3 py-1">
                {title}
              </div>
            ) : null}
            {rows.map((metric) => {
              const on = metrics.includes(metric.name)
              return (
                <CheckLine
                  key={metric.name}
                  checked={on}
                  onCheckedChange={() =>
                    toggle(metrics, setMetrics, metric.name)
                  }
                  className={cn(
                    'gap-2 border-b border-line-soft px-3 py-1.5 text-[13px] hover:bg-soft',
                    on && 'bg-primary-soft hover:bg-primary-soft',
                  )}
                >
                  <span className="block font-mono text-[12.5px]">
                    {metric.name}
                  </span>
                  <span className="line-clamp-2 text-[12.5px] text-muted-foreground">
                    {metric.label ??
                      metric.description ??
                      `From ${metric.models.join(', ')}`}
                  </span>
                </CheckLine>
              )
            })}
          </React.Fragment>
        ))}
        <ListStrip title="Where they come from">
          {catalog.models.length}
        </ListStrip>
        <Lines label="Where they come from" lined>
          {catalog.models.map((model) => (
            <Line
              key={model.name}
              aside={
                model.measures.length
                  ? counted(model.measures.length, 'measure')
                  : 'Only to split by'
              }
            >
              <span className="font-mono text-[12.5px]" title={model.table}>
                {model.table}
              </span>
            </Line>
          ))}
        </Lines>
        <Said className="px-3 py-2">
          They are written in {catalog.files.join(', ')}. The Query page,
          notebooks and BI tools count them the same way.
        </Said>
      </SideList>
      {children}
      <section
        aria-label="Run them"
        hidden={Boolean(children)}
        className="flex min-w-0 shrink-0 flex-col gap-2.5 px-3 py-2 @two/page:min-h-0 @two/page:flex-1 @two/page:shrink @two/page:overflow-auto"
      >
        <fieldset className="m-0 border-0 p-0">
          <legend className="mb-1 p-0 text-[12.5px] text-muted-foreground">
            Split them by
          </legend>
          <div className="flex flex-wrap gap-1.5">
            {usable.map((name) => (
              <span
                key={name}
                className={cn(
                  'flex items-center gap-2 rounded-md border border-line px-2 py-0.5 text-[13px]',
                  groups.includes(name) && 'border-primary bg-soft',
                )}
              >
                <CheckLine
                  checked={groups.includes(name)}
                  onCheckedChange={() => toggle(groups, setGroups, name)}
                >
                  <span className="font-mono">{name}</span>
                </CheckLine>
                {kinds[name]?.type === 'time' && groups.includes(name) ? (
                  <Select
                    aria-label={`${name} grain`}
                    value={grains[name] ?? ''}
                    onValueChange={(picked) =>
                      setGrains((items) => ({
                        ...items,
                        [name]: picked,
                      }))
                    }
                    options={[
                      ...GRAINS.map((grain) => ({
                        value: grain,
                        label: grain || 'as it is',
                      })),
                    ]}
                  />
                ) : null}
              </span>
            ))}
            {!usable.length ? (
              <span className="text-[13px] text-muted-foreground">
                Nothing splits all of these metrics.
              </span>
            ) : null}
          </div>
        </fieldset>
        <div className="grid gap-2.5 @two/page:grid-cols-[minmax(0,1fr)_200px_110px]">
          <Labelled label="Only where (one on each line)">
            <Textarea
              value={filters}
              onChange={(event) => setFilters(event.target.value)}
              rows={2}
              placeholder="status = 'complete'"
              className="font-mono"
            />
          </Labelled>
          <Labelled label="Order by">
            <Select
              aria-label="Order by"
              value={orderBy}
              onValueChange={(picked) => setOrder(picked)}
              options={[
                { value: '', label: 'What you split by' },
                ...outputs.flatMap((name) => [
                  { value: name, label: `${name}, low to high` },
                  { value: `-${name}`, label: `${name}, high to low` },
                ]),
              ]}
            />
          </Labelled>
          <Labelled label="Rows">
            <Input
              type="number"
              min={1}
              max={10000}
              value={limit}
              onChange={(event) =>
                setLimit(
                  Math.max(1, Math.min(10000, Number(event.target.value) || 1)),
                )
              }
            />
          </Labelled>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <ActionButton
            operation="v1_semantic_query"
            onClick={() => void run()}
            disabled={
              busy || !permission.allowed || (!metrics.length && !chosen.length)
            }
          >
            {busy ? 'Running…' : 'Run'}
          </ActionButton>
          <IfPage name="query">
            <ActionButton
              variant="outline"
              render={
                <Link
                  to="/query"
                  search={{
                    env,
                    sql: semanticSql(metrics, chosen, where, orderBy, limit),
                  }}
                />
              }
            >
              Open in Query
            </ActionButton>
          </IfPage>
          {!permission.allowed ? (
            <span className="text-xs text-muted-foreground">
              {permission.reason}
            </span>
          ) : null}
        </div>
        {error ? <Said tone="bad">{error}</Said> : null}
        {result ? (
          <>
            <div className="flex max-h-[480px] min-h-[160px] flex-col overflow-hidden rounded-lg border border-line">
              <Said tone="ok" className="border-b border-line px-2.5 py-1">
                {counted(result.rows.length, 'row')} from {result.engine}
                {result.has_more ? ', and there are more' : ''}
              </Said>
              <ResultsGrid
                result={{
                  columns: result.columns.map((column) => ({
                    name: column.name,
                    type: column.type,
                  })),
                  rows: result.rows,
                  has_more: result.has_more,
                }}
              />
            </div>
            <Fold title="The SQL it ran">
              <pre className="max-h-72 overflow-auto rounded-md bg-sunken p-2 font-mono text-xs whitespace-pre-wrap">
                {result.sql}
              </pre>
            </Fold>
          </>
        ) : null}
      </section>
    </div>
  )
}
