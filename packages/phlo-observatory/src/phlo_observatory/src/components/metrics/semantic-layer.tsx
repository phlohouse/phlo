/** Explore the project's semantic layer: pick metrics, group by dimensions, run. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import type { SemanticCatalog, SemanticResult } from '@/lib/data/api/semantic'
import { runSemanticQuery } from '@/lib/data/api/semantic'
import { ResultsGrid } from '@/components/query/result-views'
import { ActionButton as Button } from '@/components/phlo/action-button'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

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
}: {
  catalog: SemanticCatalog
  env: string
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
      setError(caught instanceof Error ? caught.message : 'The query failed.')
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
    <div className="flex min-h-0 flex-1 flex-col overflow-auto lg:flex-row lg:overflow-hidden">
      <aside
        aria-label="Semantic metrics"
        className="w-full shrink-0 border-b border-line p-3 lg:w-[300px] lg:overflow-y-auto lg:border-r lg:border-b-0"
      >
        <div className="mb-2 px-2 text-xs text-muted-foreground">
          Metrics · {catalog.metrics.length}
        </div>
        {catalog.metrics.map((metric) => (
          <label
            key={metric.name}
            className={cn(
              'mb-1 grid cursor-pointer gap-1 rounded-lg p-2.5 hover:bg-raised',
              metrics.includes(metric.name) && 'bg-soft',
            )}
          >
            <span className="flex items-center gap-2">
              <input
                type="checkbox"
                className="accent-primary"
                checked={metrics.includes(metric.name)}
                onChange={() => toggle(metrics, setMetrics, metric.name)}
              />
              <span className="min-w-0 flex-1 truncate font-mono text-[13px]">
                {metric.name}
              </span>
              <Badge variant="neutral">{metric.type}</Badge>
            </span>
            {metric.label || metric.description ? (
              <span className="line-clamp-2 pl-6 text-xs text-muted-foreground">
                {metric.label ?? metric.description}
              </span>
            ) : null}
            <span className="truncate pl-6 font-mono text-[11px] text-muted-foreground">
              {metric.models.join(', ')}
            </span>
          </label>
        ))}
        <div className="mb-2 mt-5 border-t border-line px-2 pt-3 text-xs text-muted-foreground">
          Semantic models · {catalog.models.length}
        </div>
        {catalog.models.map((model) => (
          <div key={model.name} className="mb-2 px-2 text-xs">
            <div className="font-mono text-[13px]">{model.name}</div>
            <div className="truncate font-mono text-[11px] text-muted-foreground">
              {model.table} · {model.measures.length} measures ·{' '}
              {model.dimensions.length} dimensions
            </div>
          </div>
        ))}
        <p className="m-2 mt-5 border-t border-line pt-3 text-xs text-muted-foreground">
          Defined in {catalog.files.join(', ')}. The phlo API, the Query page,
          notebooks and published BI datasets compute these metrics the same
          way.
        </p>
      </aside>
      <section
        aria-label="Explore metrics"
        className="flex min-w-0 shrink-0 flex-col gap-4 p-5 lg:min-h-0 lg:flex-1 lg:shrink lg:overflow-auto"
      >
        <fieldset className="m-0 border-0 p-0">
          <legend className="mb-2 text-xs text-muted-foreground">
            Group by · dimensions every selected metric can use
          </legend>
          <div className="flex flex-wrap gap-2">
            {usable.map((name) => (
              <span
                key={name}
                className={cn(
                  'flex items-center gap-2 rounded-lg border border-line px-2.5 py-1.5 text-[13px]',
                  groups.includes(name) && 'border-primary bg-soft',
                )}
              >
                <label className="flex cursor-pointer items-center gap-2">
                  <input
                    type="checkbox"
                    className="accent-primary"
                    checked={groups.includes(name)}
                    onChange={() => toggle(groups, setGroups, name)}
                  />
                  <span className="font-mono">{name}</span>
                </label>
                {kinds[name]?.type === 'time' && groups.includes(name) ? (
                  <select
                    aria-label={`${name} grain`}
                    value={grains[name] ?? ''}
                    onChange={(event) =>
                      setGrains((items) => ({
                        ...items,
                        [name]: event.target.value,
                      }))
                    }
                    className="rounded border border-input bg-card px-1 text-xs"
                  >
                    {GRAINS.map((grain) => (
                      <option key={grain} value={grain}>
                        {grain || 'as stored'}
                      </option>
                    ))}
                  </select>
                ) : null}
              </span>
            ))}
            {!usable.length ? (
              <span className="text-sm text-muted-foreground">
                The selected metrics share no dimension.
              </span>
            ) : null}
          </div>
        </fieldset>
        <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_200px_110px]">
          <label className="grid gap-1.5 text-xs text-muted-foreground">
            Filters (one per line, on dimensions)
            <textarea
              value={filters}
              onChange={(event) => setFilters(event.target.value)}
              rows={2}
              placeholder="status = 'complete'"
              className="rounded-lg border border-input bg-card p-2 font-mono text-[13px] text-foreground"
            />
          </label>
          <label className="grid content-start gap-1.5 text-xs text-muted-foreground">
            Order by
            <select
              value={orderBy}
              onChange={(event) => setOrder(event.target.value)}
              className="h-9 rounded-lg border border-input bg-card px-2 text-[13px] text-foreground"
            >
              <option value="">Dimensions</option>
              {outputs.map((name) => (
                <React.Fragment key={name}>
                  <option value={name}>{name} ascending</option>
                  <option value={`-${name}`}>{name} descending</option>
                </React.Fragment>
              ))}
            </select>
          </label>
          <label className="grid content-start gap-1.5 text-xs text-muted-foreground">
            Rows
            <input
              type="number"
              min={1}
              max={10000}
              value={limit}
              onChange={(event) =>
                setLimit(
                  Math.max(1, Math.min(10000, Number(event.target.value) || 1)),
                )
              }
              className="h-9 rounded-lg border border-input bg-card px-2 text-[13px] text-foreground"
            />
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            operation="v1_semantic_query"
            onClick={() => void run()}
            disabled={
              busy || !permission.allowed || (!metrics.length && !chosen.length)
            }
          >
            {busy ? 'Running…' : 'Run'}
          </Button>
          <Button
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
            Open as semantic SQL
          </Button>
          {!permission.allowed ? (
            <span className="text-xs text-muted-foreground">
              {permission.reason}
            </span>
          ) : null}
        </div>
        {error ? (
          <p role="alert" className="m-0 text-sm text-bad-text">
            {error}
          </p>
        ) : null}
        {result ? (
          <>
            <div className="flex max-h-[480px] min-h-[160px] flex-col overflow-hidden rounded-lg border border-line">
              <p
                role="status"
                className="m-0 border-b border-line px-3 py-2 text-xs text-ok-text"
              >
                {result.rows.length} rows on {result.engine}
                {result.has_more
                  ? ' · more rows available, raise the row limit'
                  : ''}
              </p>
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
            <details>
              <summary className="cursor-pointer text-xs text-link">
                SQL run on {result.engine} ({result.dialect})
              </summary>
              <pre className="max-h-72 overflow-auto rounded-lg bg-background p-3 font-mono text-xs whitespace-pre-wrap">
                {result.sql}
              </pre>
            </details>
          </>
        ) : null}
      </section>
    </div>
  )
}
