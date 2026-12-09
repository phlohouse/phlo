/**
 * Capability-gated Data Catalogue page: faceted search, asset overview/schema/
 * lineage/history tabs with inline editing, and business glossary tree.
 */
import * as React from 'react'
import { createFileRoute } from '@tanstack/react-router'
import type {
  CatalogAssetDetail,
  CatalogChange,
  CatalogLineageGraph,
  CatalogSearchResponse,
  CatalogTermTreeNode,
} from '@/lib/data/api/data-catalog'
import {
  getCatalogAssetDetail,
  getCatalogChanges,
  getCatalogLineage,
  getCatalogStatus,
  getCatalogTermTree,
  patchCatalogAsset,
  searchCatalogAssets,
} from '@/lib/data/api/data-catalog'
import { PageHeader } from '@/components/phlo/page'

type LoaderResult =
  | { kind: 'disabled'; status: string }
  | {
      kind: 'ready'
      search: CatalogSearchResponse
      terms: Array<CatalogTermTreeNode>
    }

const EMPTY_SEARCH: CatalogSearchResponse = {
  items: [],
  total: 0,
  facets: {
    kind: [],
    namespace: [],
    engine: [],
    owner: [],
    tag: [],
    term: [],
    classification: [],
    quality_status: [],
    freshness: [],
  },
}

export const Route = createFileRoute('/_app/catalog')({
  loader: async (): Promise<LoaderResult> => {
    try {
      const status = await getCatalogStatus()
      if (!status.enabled || status.status !== 'ok') {
        return { kind: 'disabled', status: status.status }
      }
      const [search, terms] = await Promise.all([
        searchCatalogAssets({ data: { limit: 50 } }),
        getCatalogTermTree(),
      ])
      return { kind: 'ready', search, terms }
    } catch {
      return { kind: 'disabled', status: 'unavailable' }
    }
  },
  head: () => ({ meta: [{ title: 'Catalogue · phlo' }] }),
  component: CatalogPage,
})

function TermTreeList({ nodes }: { nodes: Array<CatalogTermTreeNode> }) {
  if (!nodes.length) return null
  return (
    <ul className="space-y-2 pl-4">
      {nodes.map((node) => (
        <li
          key={node.term.id}
          className="rounded border border-border-card p-3"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium">{node.term.name}</span>
            <span className="rounded bg-soft px-2 py-0.5 text-xs text-muted-foreground">
              {node.asset_count} {node.asset_count === 1 ? 'asset' : 'assets'}
            </span>
          </div>
          {node.term.definition ? (
            <p className="mt-1 text-sm text-muted-foreground">
              {node.term.definition}
            </p>
          ) : null}
          {node.children.length ? (
            <div className="mt-2">
              <TermTreeList nodes={node.children} />
            </div>
          ) : null}
        </li>
      ))}
    </ul>
  )
}

function FacetPills({
  facets,
  activeFacet,
  onToggle,
}: {
  facets: CatalogSearchResponse['facets']
  activeFacet: string
  onToggle: (facet: string) => void
}) {
  const pills = [
    ...facets.kind.map((b) => ({
      key: `kind:${b.value}`,
      label: `${b.value} (${b.count})`,
    })),
    ...facets.quality_status.map((b) => ({
      key: `quality:${b.value}`,
      label: `quality:${b.value} (${b.count})`,
    })),
    ...facets.freshness.map((b) => ({
      key: `freshness:${b.value}`,
      label: `freshness:${b.value} (${b.count})`,
    })),
  ]

  return (
    <div className="flex flex-wrap gap-1.5">
      {pills.map((pill) => {
        const selected = activeFacet === pill.key
        return (
          <button
            key={pill.key}
            type="button"
            onClick={() => onToggle(selected ? '' : pill.key)}
            className={`rounded-full border px-2.5 py-0.5 text-xs ${
              selected
                ? 'border-foreground bg-foreground text-background'
                : 'border-border-card text-muted-foreground'
            }`}
          >
            {pill.label}
          </button>
        )
      })}
    </div>
  )
}

function AssetOverviewTab({
  asset,
  draftDescription,
  saving,
  saveMessage,
  onDraftChange,
  onSave,
}: {
  asset: CatalogAssetDetail
  draftDescription: string
  saving: boolean
  saveMessage: string | null
  onDraftChange: (value: string) => void
  onSave: (event: React.FormEvent) => void
}) {
  return (
    <div className="space-y-4 text-sm">
      <form onSubmit={onSave} className="space-y-2">
        <label
          htmlFor="catalog-asset-desc"
          className="block text-xs font-medium text-muted-foreground"
        >
          Description ({asset.description_source})
        </label>
        <textarea
          id="catalog-asset-desc"
          rows={3}
          value={draftDescription}
          onChange={(e) => onDraftChange(e.target.value)}
          className="w-full rounded-md border border-border-card bg-background p-2 text-sm"
        />
        <div className="flex items-center gap-2">
          <button
            type="submit"
            disabled={saving}
            className="rounded-md bg-foreground px-3 py-1 text-xs font-medium text-background disabled:opacity-50"
          >
            {saving ? 'Saving…' : 'Save description'}
          </button>
          {saveMessage ? (
            <span className="text-xs text-muted-foreground">{saveMessage}</span>
          ) : null}
        </div>
      </form>

      <dl className="grid grid-cols-2 gap-2 text-xs">
        <div>
          <dt className="text-muted-foreground">Engine</dt>
          <dd>{asset.engine || '—'}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Store</dt>
          <dd>{asset.store || '—'}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Owners</dt>
          <dd>
            {asset.owners.map((o) => `${o.principal} (${o.role})`).join(', ') ||
              'Unassigned'}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Tags</dt>
          <dd>{asset.tags.map((t) => t.name).join(', ') || 'None'}</dd>
        </div>
      </dl>

      {asset.signals.length ? (
        <div>
          <h3 className="text-xs font-medium text-muted-foreground">Signals</h3>
          <ul className="mt-1 flex flex-wrap gap-2">
            {asset.signals.map((sig) => (
              <li
                key={sig.kind}
                className="rounded border border-border-card px-2 py-0.5 text-xs"
              >
                {sig.kind}: <strong>{sig.status}</strong>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  )
}

function AssetSchemaTab({ asset }: { asset: CatalogAssetDetail }) {
  return (
    <table className="w-full text-left text-xs">
      <thead>
        <tr className="border-b border-border-card text-muted-foreground">
          <th className="py-1.5">Column</th>
          <th className="py-1.5">Type</th>
          <th className="py-1.5">Classification / Policy</th>
          <th className="py-1.5">Description</th>
        </tr>
      </thead>
      <tbody>
        {asset.columns.map((col) => (
          <tr key={col.name} className="border-b border-border-card/50">
            <td className="py-1.5 font-mono">{col.name}</td>
            <td className="py-1.5 font-mono">{col.data_type}</td>
            <td className="py-1.5">
              {[
                col.classification,
                col.masked_by ? `mask:${col.masked_by}` : null,
              ]
                .filter(Boolean)
                .join(' · ') || '—'}
            </td>
            <td className="py-1.5 text-muted-foreground">
              {col.description ?? '—'}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function AssetLineageTab({
  lineage,
  showColumnLineage,
  onToggleColumns,
}: {
  lineage: CatalogLineageGraph | null
  showColumnLineage: boolean
  onToggleColumns: (next: boolean) => void
}) {
  return (
    <div className="space-y-3 text-xs">
      <label className="inline-flex items-center gap-2">
        <input
          type="checkbox"
          checked={showColumnLineage}
          onChange={(e) => onToggleColumns(e.target.checked)}
        />
        Show column-level lineage
      </label>
      {lineage?.edges.length ? (
        <ul className="space-y-2">
          {lineage.edges.map((edge) => (
            <li
              key={`${edge.upstream_id}-${edge.downstream_id}-${edge.source}`}
              className="rounded border border-border-card p-2"
            >
              <div className="font-mono">
                {edge.upstream_urn} → {edge.downstream_urn}
              </div>
              {showColumnLineage && edge.column_map ? (
                <pre className="mt-1 overflow-x-auto text-[11px] text-muted-foreground">
                  {JSON.stringify(edge.column_map, null, 2)}
                </pre>
              ) : null}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-muted-foreground">
          No lineage edges recorded for this asset.
        </p>
      )}
    </div>
  )
}

function AssetHistoryTab({ changes }: { changes: Array<CatalogChange> }) {
  return (
    <ul className="space-y-2 text-xs">
      {changes.map((c) => (
        <li
          key={c.id}
          className="flex items-center justify-between rounded border border-border-card p-2"
        >
          <span>
            <strong>{c.entity_type}</strong> {c.action} by{' '}
            <span className="font-mono">{c.who}</span>
          </span>
          <span className="text-muted-foreground">{c.created_at}</span>
        </li>
      ))}
      {!changes.length ? (
        <li className="text-muted-foreground">No change history recorded.</li>
      ) : null}
    </ul>
  )
}

function AssetDetailPanel({
  asset,
  lineage,
  changes,
  draftDescription,
  saving,
  saveMessage,
  showColumnLineage,
  onDraftChange,
  onSave,
  onToggleColumns,
}: {
  asset: CatalogAssetDetail | null
  lineage: CatalogLineageGraph | null
  changes: Array<CatalogChange>
  draftDescription: string
  saving: boolean
  saveMessage: string | null
  showColumnLineage: boolean
  onDraftChange: (value: string) => void
  onSave: (event: React.FormEvent) => void
  onToggleColumns: (next: boolean) => void
}) {
  const [detailTab, setDetailTab] = React.useState<
    'overview' | 'schema' | 'lineage' | 'history'
  >('overview')

  if (!asset) {
    return (
      <section
        className="rounded-lg border border-border-card p-4"
        aria-label="Asset detail"
      >
        <p className="text-sm text-muted-foreground">
          Select an asset to inspect its overview, schema, lineage, and change
          history.
        </p>
      </section>
    )
  }

  return (
    <section
      className="rounded-lg border border-border-card p-4"
      aria-label="Asset detail"
    >
      <div className="space-y-4">
        <div>
          <h2 className="text-base font-semibold">{asset.name}</h2>
          <p className="font-mono text-xs text-muted-foreground">{asset.urn}</p>
        </div>

        <div className="flex gap-2 border-b border-border-card pb-2">
          {(['overview', 'schema', 'lineage', 'history'] as const).map(
            (tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setDetailTab(tab)}
                className={`rounded px-2.5 py-1 text-xs font-medium capitalize ${
                  detailTab === tab
                    ? 'bg-foreground text-background'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                {tab}
              </button>
            ),
          )}
        </div>

        {detailTab === 'overview' ? (
          <AssetOverviewTab
            asset={asset}
            draftDescription={draftDescription}
            saving={saving}
            saveMessage={saveMessage}
            onDraftChange={onDraftChange}
            onSave={onSave}
          />
        ) : null}
        {detailTab === 'schema' ? <AssetSchemaTab asset={asset} /> : null}
        {detailTab === 'lineage' ? (
          <AssetLineageTab
            lineage={lineage}
            showColumnLineage={showColumnLineage}
            onToggleColumns={onToggleColumns}
          />
        ) : null}
        {detailTab === 'history' ? <AssetHistoryTab changes={changes} /> : null}
      </div>
    </section>
  )
}

function CatalogPage() {
  const initial = Route.useLoaderData()
  const [view, setView] = React.useState<'search' | 'glossary'>('search')
  const [query, setQuery] = React.useState('')
  const [activeFacet, setActiveFacet] = React.useState('')
  const [searchResult, setSearchResult] = React.useState<CatalogSearchResponse>(
    initial.kind === 'ready' ? initial.search : EMPTY_SEARCH,
  )
  const [selectedAsset, setSelectedAsset] =
    React.useState<CatalogAssetDetail | null>(null)
  const [lineage, setLineage] = React.useState<CatalogLineageGraph | null>(null)
  const [showColumnLineage, setShowColumnLineage] = React.useState(true)
  const [changes, setChanges] = React.useState<Array<CatalogChange>>([])
  const [draftDescription, setDraftDescription] = React.useState('')
  const [saving, setSaving] = React.useState(false)
  const [saveMessage, setSaveMessage] = React.useState<string | null>(null)

  const runSearch = React.useCallback(async (q: string, facets: string) => {
    setSearchResult(
      await searchCatalogAssets({ data: { q, facets, limit: 50 } }),
    )
  }, [])

  const selectAsset = React.useCallback(
    async (id: string) => {
      setSaveMessage(null)
      const [detail, lin, hist] = await Promise.all([
        getCatalogAssetDetail({ data: { id } }),
        getCatalogLineage({ data: { id, columns: showColumnLineage } }),
        getCatalogChanges({ data: { assetId: id } }),
      ])
      setSelectedAsset(detail)
      setDraftDescription(detail.human_description ?? detail.description ?? '')
      setLineage(lin)
      setChanges(hist)
    },
    [showColumnLineage],
  )

  const handleSaveDescription = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!selectedAsset) return
    setSaving(true)
    setSaveMessage(null)
    try {
      const updated = await patchCatalogAsset({
        data: { id: selectedAsset.id, description: draftDescription },
      })
      setSelectedAsset(updated)
      setSaveMessage('Description saved.')
      await runSearch(query, activeFacet)
    } catch {
      setSaveMessage(
        'Unable to save description (check catalog.edit permission).',
      )
    } finally {
      setSaving(false)
    }
  }

  if (initial.kind === 'disabled') {
    return (
      <>
        <PageHeader title="Catalogue" />
        <div className="p-6">
          <div className="max-w-xl rounded-lg border border-border-card p-5">
            <h2 className="text-base font-medium">
              Data catalogue is not enabled ({initial.status})
            </h2>
            <p className="mt-2 text-sm text-muted-foreground">
              Add the lightweight catalogue service to this lakehouse with{' '}
              <code className="rounded bg-soft px-1.5 py-0.5 font-mono text-xs">
                phlo services add catalog
              </code>{' '}
              and set{' '}
              <code className="font-mono text-xs">PHLO_CATALOG_URL</code>.
            </p>
          </div>
        </div>
      </>
    )
  }

  return (
    <>
      <PageHeader title="Catalogue" />
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-4 lg:p-7">
        <div className="flex gap-2" role="tablist" aria-label="Catalogue views">
          <button
            type="button"
            role="tab"
            aria-selected={view === 'search'}
            onClick={() => setView('search')}
            className={`rounded-md px-3 py-1.5 text-sm font-medium ${
              view === 'search'
                ? 'bg-foreground text-background'
                : 'border border-border-card text-foreground'
            }`}
          >
            Assets ({searchResult.total})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={view === 'glossary'}
            onClick={() => setView('glossary')}
            className={`rounded-md px-3 py-1.5 text-sm font-medium ${
              view === 'glossary'
                ? 'bg-foreground text-background'
                : 'border border-border-card text-foreground'
            }`}
          >
            Glossary ({initial.terms.length})
          </button>
        </div>

        {view === 'glossary' ? (
          <section aria-label="Business glossary">
            {initial.terms.length ? (
              <TermTreeList nodes={initial.terms} />
            ) : (
              <p className="text-sm text-muted-foreground">
                No glossary terms defined yet.
              </p>
            )}
          </section>
        ) : (
          <div className="grid min-h-0 flex-1 gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
            <section className="flex flex-col gap-3" aria-label="Asset search">
              <form
                className="flex gap-2"
                onSubmit={(e) => {
                  e.preventDefault()
                  void runSearch(query, activeFacet)
                }}
              >
                <input
                  type="search"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search assets, columns, tags, or glossary terms…"
                  aria-label="Search catalogue"
                  className="flex-1 rounded-md border border-border-card bg-background px-3 py-1.5 text-sm"
                />
                <button
                  type="submit"
                  className="rounded-md bg-foreground px-3 py-1.5 text-sm font-medium text-background"
                >
                  Search
                </button>
              </form>

              <FacetPills
                facets={searchResult.facets}
                activeFacet={activeFacet}
                onToggle={(next) => {
                  setActiveFacet(next)
                  void runSearch(query, next)
                }}
              />

              <ul className="space-y-2">
                {searchResult.items.map((item) => (
                  <li key={item.id}>
                    <button
                      type="button"
                      onClick={() => void selectAsset(item.id)}
                      className={`w-full rounded-lg border p-3 text-left transition ${
                        selectedAsset?.id === item.id
                          ? 'border-foreground bg-soft'
                          : 'border-border-card hover:bg-soft/60'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium">{item.name}</span>
                        <span className="rounded bg-soft px-1.5 py-0.5 font-mono text-xs text-muted-foreground">
                          {item.kind}
                        </span>
                      </div>
                      <p className="mt-0.5 truncate font-mono text-xs text-muted-foreground">
                        {item.urn}
                      </p>
                      {item.description ? (
                        <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">
                          {item.description}
                        </p>
                      ) : null}
                    </button>
                  </li>
                ))}
                {!searchResult.items.length ? (
                  <li className="text-sm text-muted-foreground">
                    No matching assets found.
                  </li>
                ) : null}
              </ul>
            </section>

            <AssetDetailPanel
              asset={selectedAsset}
              lineage={lineage}
              changes={changes}
              draftDescription={draftDescription}
              saving={saving}
              saveMessage={saveMessage}
              showColumnLineage={showColumnLineage}
              onDraftChange={setDraftDescription}
              onSave={(e) => void handleSaveDescription(e)}
              onToggleColumns={(next) => {
                setShowColumnLineage(next)
                if (selectedAsset) {
                  void getCatalogLineage({
                    data: { id: selectedAsset.id, columns: next },
                  }).then(setLineage)
                }
              }}
            />
          </div>
        )}
      </div>
    </>
  )
}
