/** Real load receipts and scoped ingestion runs with explicit provenance boundaries. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { DownloadIcon } from 'lucide-react'
import { getLoads } from '@/lib/data/api/loads'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { DataTable } from '@/components/ui/table'
import { Said } from '@/components/ui/notice'
import { SidePanel } from '@/components/ui/side'
import { Heading } from '@/components/ui/heading'
import { Input } from '@/components/ui/input'
import { FactGrid } from '@/components/ui/facts'
import { Mono } from '@/components/phlo/status'
import { Select } from '@/components/ui/select'
import type { LoadObservation, LoadsPage } from '@/lib/data/api/loads'

function statusLabel(status: string) {
  return status.replaceAll('_', ' ')
}
function statusVariant(status: string) {
  return status === 'loaded' || status === 'run_success'
    ? 'ok'
    : /fail|cancel/.test(status)
      ? 'bad'
      : 'neutral'
}
function formatBytes(bytes: number | null) {
  if (bytes === null) return 'Not recorded'
  return bytes < 1024 ? `${bytes} B` : `${(bytes / 1024).toFixed(1)} KiB`
}
function exportObservations(
  data: LoadsPage,
  items: Array<LoadObservation>,
  pages: number,
) {
  const url = URL.createObjectURL(
    new Blob(
      [
        JSON.stringify(
          { ...data, items, scope: 'filtered_loaded_pages', pages },
          null,
          2,
        ),
      ],
      {
        type: 'application/json',
      },
    ),
  )
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `phlo-load-observations-${data.env}.json`
  anchor.click()
  URL.revokeObjectURL(url)
}

export function LoadsInventory({ data }: { data: LoadsPage }) {
  return (
    <PagedLoadsInventory
      key={JSON.stringify([data.env, data.observed_at])}
      initial={data}
    />
  )
}

function PagedLoadsInventory({ initial }: { initial: LoadsPage }) {
  const [data, setData] = React.useState(initial)
  const [pages, setPages] = React.useState(1)
  const [loading, setLoading] = React.useState(false)
  const [error, setError] = React.useState('')
  const [status, setStatus] = React.useState('all')
  const [source, setSource] = React.useState('all')
  const [search, setSearch] = React.useState('')
  const [selectedId, setSelectedId] = React.useState(
    data.items.find((item) => item.status === 'loaded')?.id ??
      data.items[0]?.id,
  )
  const items = data.items.filter(
    (item) =>
      (status === 'all' || item.status === status) &&
      (source === 'all' || item.source === source) &&
      [item.name, item.upload_filename, item.relation, item.run_id, item.ref]
        .join(' ')
        .toLowerCase()
        .includes(search.toLowerCase()),
  )
  const selected = items.find((item) => item.id === selectedId) ?? items[0]
  const statuses = [...new Set(data.items.map((item) => item.status))].sort()
  const sources = [...new Set(data.items.map((item) => item.source))].sort()
  async function more() {
    if (loading || !data.next_cursor) return
    setLoading(true)
    setError('')
    try {
      const page = await getLoads({
        data: { env: data.env, after: data.next_cursor },
      })
      setData((current) => ({
        ...page,
        items: [
          ...current.items,
          ...page.items.filter(
            (item) =>
              !current.items.some((existing) => existing.id === item.id),
          ),
        ],
        truncated: current.truncated || page.truncated,
        limitations: [
          ...new Set([...current.limitations, ...page.limitations]),
        ],
      }))
      setPages((count) => count + 1)
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : 'More load observations could not be read.',
      )
    } finally {
      setLoading(false)
    }
  }
  return (
    <div className="grid min-h-0 min-w-0 flex-1 overflow-y-auto xl:grid-cols-[minmax(0,1fr)_340px]">
      <section aria-label="Load inventory" className="min-w-0 space-y-4 p-5">
        <div className="flex flex-wrap items-end gap-3">
          <label className="grid gap-1 text-xs text-muted-foreground">
            Source
            <Select
              aria-label="Source"
              value={source}
              onValueChange={setSource}
              options={[
                { value: 'all', label: 'All sources' },
                ...sources.map((value) => ({ value, label: value })),
              ]}
            />
          </label>
          <label className="grid gap-1 text-xs text-muted-foreground">
            Status
            <Select
              aria-label="Status"
              value={status}
              onValueChange={setStatus}
              options={[
                { value: 'all', label: 'All statuses' },
                ...statuses.map((value) => ({
                  value,
                  label: statusLabel(value),
                })),
              ]}
            />
          </label>
          <label className="grid min-w-0 flex-1 basis-48 gap-1 text-xs text-muted-foreground">
            Find a file, table or run
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="min-w-0"
            />
          </label>
          <Button
            variant="outline"
            onClick={() => exportObservations(data, items, pages)}
          >
            <DownloadIcon className="size-4" /> Export observations
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          {items.length} visible observations from {data.items.length} loaded
          across {pages} {pages === 1 ? 'page' : 'pages'}. Filters and export
          apply only to loaded pages
          {data.truncated ? ' · bounded results, more may exist' : ''}. CSV
          receipts and ingestion runs have different grains; their row counts
          are not added together.
        </p>
        {items.length ? (
          <DataTable
            label="Loads"
            rows={items}
            rowKey={(item) => item.id}
            isSelected={(item) => selected?.id === item.id}
            columns={[
              {
                key: 'name',
                head: 'File or observation',
                cell: (item) => (
                  <>
                    <Button
                      variant="link"
                      onClick={() => setSelectedId(item.id)}
                      aria-pressed={selected?.id === item.id}
                      className="block max-w-60 truncate font-mono text-[12.5px]"
                    >
                      {item.upload_filename ?? item.name}
                    </Button>
                    <span className="block text-xs text-muted-foreground">
                      {item.evidence_kind === 'ingestion_run'
                        ? 'Ingestion run · file not recorded'
                        : item.evidence_kind === 'csv_attempt'
                          ? 'Prior CSV attempt'
                          : 'Private CSV receipt'}
                    </span>
                  </>
                ),
              },
              { key: 'source', head: 'Source', cell: (item) => item.source },
              {
                key: 'observed',
                head: 'Observed',
                cell: (item) => (
                  <>
                    {item.observed_at
                      ? new Date(item.observed_at).toLocaleString()
                      : 'Not recorded'}
                    <span className="block text-xs text-muted-foreground">
                      {item.timestamp_basis?.replaceAll('_', ' ') ??
                        'Timestamp basis not recorded'}
                    </span>
                  </>
                ),
              },
              {
                key: 'rows',
                head: 'Rows',
                kind: 'number',
                cell: (item) => item.rows?.toLocaleString() ?? 'Not recorded',
              },
              {
                key: 'size',
                head: 'Size',
                kind: 'number',
                cell: (item) => formatBytes(item.byte_count),
              },
              {
                key: 'into',
                head: 'Into',
                kind: 'code',
                cell: (item) => item.relation ?? 'Not recorded',
              },
              {
                key: 'status',
                head: 'Status',
                cell: (item) => (
                  <Badge variant={statusVariant(item.status)}>
                    {statusLabel(item.status)}
                  </Badge>
                ),
              },
            ]}
          />
        ) : (
          <p className="rounded-lg border border-line p-6 text-sm">
            No authorized observations match these filters.
          </p>
        )}
        {data.next_cursor ? (
          <div className="grid justify-items-start gap-2">
            <Button
              variant="outline"
              disabled={loading}
              onClick={() => void more()}
            >
              {loading
                ? 'Loading observations…'
                : error
                  ? 'Retry loading observations'
                  : 'Load more observations'}
            </Button>
            <Said>
              More authorized observations may exist, even when this filter has
              no matches.
            </Said>
          </div>
        ) : (
          <Said>
            No continuation is available. Coverage may still be incomplete; see
            evidence limits.
          </Said>
        )}
        {error ? <Said tone="bad">{error}</Said> : null}
        <details className="text-xs text-muted-foreground">
          <summary className="cursor-pointer">
            Evidence coverage and limits
          </summary>
          <ul className="mt-3 list-disc space-y-2 pl-4">
            {data.limitations.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
          <p className="mt-3">
            Inventory read at {new Date(data.observed_at).toLocaleString()}.
          </p>
        </details>
      </section>
      <SidePanel from="xl" aria-label="Selected load evidence">
        {selected ? (
          <LoadEvidence item={selected} env={data.env} />
        ) : (
          <p className="text-sm text-muted-foreground">
            Choose an observation to inspect its recorded evidence.
          </p>
        )}
      </SidePanel>
    </div>
  )
}
function LoadEvidence({ item, env }: { item: LoadObservation; env: string }) {
  const fields = [
    ['Original filename', item.upload_filename],
    ['Uploaded by', item.upload_actor],
    ['Uploaded at (not load time)', item.upload_created_at],
    ['Observation timestamp', item.observed_at],
    ['Timestamp basis', item.timestamp_basis?.replaceAll('_', ' ')],
    ['Run started', item.run_started_at],
    ['Run ended', item.run_ended_at],
    ['Source', item.source],
    ['Into', item.relation],
    ['Reference', item.ref],
    ['Rows', item.rows === null ? null : String(item.rows)],
    ['Row meaning', item.rows_basis],
    [
      'Original bytes',
      item.byte_count === null ? null : String(item.byte_count),
    ],
    ['Checksum', item.checksum],
    ['Run', item.run_id],
    ['Job', item.job_id],
    ['Reference hash', item.ref_hash],
    ['Snapshot', item.snapshot_id],
    [
      'Review revision',
      item.review_version === null ? null : String(item.review_version),
    ],
    ['Recipe digest', item.recipe_digest],
  ]
  return (
    <>
      <Badge variant={statusVariant(item.status)}>
        {statusLabel(item.status)}
      </Badge>
      <Heading level={2}>{item.name}</Heading>
      <p className="text-xs leading-relaxed text-muted-foreground">
        {item.detail}
      </p>
      <FactGrid
        items={fields.map(
          ([name, value]) =>
            [name, <Mono>{value ?? 'Not recorded'}</Mono>] as const,
        )}
      />
      <div className="flex flex-wrap gap-3 border-t border-line pt-4 text-xs">
        <Link
          to="/assets/$assetId"
          params={{ assetId: item.asset_id }}
          search={{ env }}
          className="text-link"
        >
          Inspect asset
        </Link>
        {item.run_id &&
        item.job_id &&
        item.evidence_kind === 'ingestion_run' ? (
          <Link
            to="/runs/$runId"
            params={{ runId: item.run_id }}
            search={{ env }}
            className="text-link"
          >
            Open run
          </Link>
        ) : null}
        {item.upload_id ? (
          <Link
            to="/sources"
            search={{ env, tab: 'upload', upload: item.upload_id }}
            className="text-link"
          >
            Open private upload
          </Link>
        ) : null}
      </div>
    </>
  )
}
