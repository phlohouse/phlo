/**
 * phlo-catalog Observatory extension UI module.
 *
 * Served dynamically by phlo-api at /api/v1/extensions/catalog/assets/catalog.js
 * and mounted inside Observatory's generic /extensions/$name host route.
 */

function apiFetch(path, options = {}) {
  const hostFetch = typeof globalThis !== 'undefined' ? globalThis.__phloApiFetch : null
  if (typeof hostFetch === 'function') {
    return hostFetch(path, {
      method: options.method || 'GET',
      body: options.body,
    })
  }
  return fetch(path, {
    credentials: 'same-origin',
    headers: { 'content-type': 'application/json', ...(options.headers || {}) },
    ...options,
  }).then(async (resp) => {
    if (!resp.ok) {
      throw new Error(`Request failed (${resp.status})`)
    }
    return resp.status === 204 ? null : resp.json()
  })
}

export function CatalogExtensionPage() {
  const React = typeof globalThis !== 'undefined' ? globalThis.__phloReact : null
  if (!React) return 'React runtime is not available for phlo-catalog extension.'

  const { useCallback, useEffect, useState } = React
  const el = React.createElement

  const [status, setStatus] = useState(null)
  const [view, setView] = useState('search')
  const [query, setQuery] = useState('')
  const [activeFacet, setActiveFacet] = useState('')
  const [searchResult, setSearchResult] = useState({ items: [], total: 0, facets: {} })
  const [terms, setTerms] = useState([])
  const [selected, setSelected] = useState(null)
  const [detailTab, setDetailTab] = useState('overview')
  const [lineage, setLineage] = useState(null)
  const [showColumns, setShowColumns] = useState(true)
  const [changes, setChanges] = useState([])
  const [draftDesc, setDraftDesc] = useState('')
  const [saveMsg, setSaveMsg] = useState(null)

  const runSearch = useCallback(async (q, facets) => {
    const params = new URLSearchParams({ limit: '50' })
    if (q.trim()) params.set('q', q.trim())
    if (facets) params.set('facets', facets)
    const data = await apiFetch(`/api/v1/catalog/assets?${params.toString()}`)
    setSearchResult(data)
  }, [])

  useEffect(() => {
    let active = true
    apiFetch('/api/v1/catalog/status')
      .then(async (st) => {
        if (!active) return
        setStatus(st)
        if (st.enabled && st.status === 'ok') {
          const [assets, termTree] = await Promise.all([
            apiFetch('/api/v1/catalog/assets?limit=50'),
            apiFetch('/api/v1/catalog/terms/tree'),
          ])
          if (!active) return
          setSearchResult(assets)
          setTerms(termTree)
        }
      })
      .catch(() => {
        if (active) setStatus({ enabled: false, status: 'unavailable' })
      })
    return () => {
      active = false
    }
  }, [])

  const selectAsset = async (id) => {
    setSaveMsg(null)
    const [detail, lin, hist] = await Promise.all([
      apiFetch(`/api/v1/catalog/assets/${encodeURIComponent(id)}`),
      apiFetch(
        `/api/v1/catalog/assets/${encodeURIComponent(id)}/lineage?direction=both&depth=3&columns=${showColumns ? 'true' : 'false'}`,
      ),
      apiFetch(`/api/v1/catalog/changes?asset_id=${encodeURIComponent(id)}&limit=50`),
    ])
    setSelected(detail)
    setDraftDesc(detail.human_description || detail.description || '')
    setLineage(lin)
    setChanges(hist)
  }

  const saveDescription = async (event) => {
    event.preventDefault()
    if (!selected) return
    setSaveMsg('Saving…')
    try {
      const updated = await apiFetch(
        `/api/v1/catalog/assets/${encodeURIComponent(selected.id)}`,
        {
          method: 'PATCH',
          body: JSON.stringify({ description: draftDesc }),
        },
      )
      setSelected(updated)
      setSaveMsg('Saved.')
      await runSearch(query, activeFacet)
    } catch {
      setSaveMsg('Unable to save (check catalog.edit permission).')
    }
  }

  if (!status) {
    return el('p', { className: 'text-sm text-muted-foreground' }, 'Checking catalogue status…')
  }

  if (!status.enabled || status.status !== 'ok') {
    return el(
      'div',
      { className: 'max-w-xl rounded-lg border border-border-card p-5 text-sm' },
      el('h2', { className: 'font-medium' }, `Catalogue service is ${status.status}`),
      el(
        'p',
        { className: 'mt-2 text-muted-foreground' },
        'Start the catalog service (`phlo services add catalog`) and configure PHLO_CATALOG_URL.',
      ),
    )
  }

  const facets = searchResult.facets || {}
  const pills = [
    ...(facets.kind || []).map((b) => ({ key: `kind:${b.value}`, label: `${b.value} (${b.count})` })),
    ...(facets.quality_status || []).map((b) => ({
      key: `quality:${b.value}`,
      label: `quality:${b.value} (${b.count})`,
    })),
    ...(facets.freshness || []).map((b) => ({
      key: `freshness:${b.value}`,
      label: `freshness:${b.value} (${b.count})`,
    })),
  ]

  const renderTermNodes = (nodes) =>
    el(
      'ul',
      { className: 'space-y-2 pl-4' },
      nodes.map((n) =>
        el(
          'li',
          { key: n.term.id, className: 'rounded border border-border-card p-3 text-sm' },
          el(
            'div',
            { className: 'flex items-center justify-between' },
            el('strong', null, n.term.name),
            el('span', { className: 'text-xs text-muted-foreground' }, `${n.asset_count} assets`),
          ),
          n.term.definition
            ? el('p', { className: 'mt-1 text-muted-foreground' }, n.term.definition)
            : null,
          n.children && n.children.length ? renderTermNodes(n.children) : null,
        ),
      ),
    )

  return el(
    'div',
    { className: 'flex flex-col gap-4' },
    el(
      'div',
      { className: 'flex gap-2', role: 'tablist' },
      el(
        'button',
        {
          type: 'button',
          onClick: () => setView('search'),
          className: `rounded-md px-3 py-1.5 text-sm font-medium ${view === 'search' ? 'bg-foreground text-background' : 'border border-border-card'}`,
        },
        `Assets (${searchResult.total})`,
      ),
      el(
        'button',
        {
          type: 'button',
          onClick: () => setView('glossary'),
          className: `rounded-md px-3 py-1.5 text-sm font-medium ${view === 'glossary' ? 'bg-foreground text-background' : 'border border-border-card'}`,
        },
        `Glossary (${terms.length})`,
      ),
    ),
    view === 'glossary'
      ? terms.length
        ? renderTermNodes(terms)
        : el('p', { className: 'text-sm text-muted-foreground' }, 'No glossary terms defined yet.')
      : el(
          'div',
          { className: 'grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]' },
          el(
            'section',
            { className: 'flex flex-col gap-3' },
            el(
              'form',
              {
                className: 'flex gap-2',
                onSubmit: (e) => {
                  e.preventDefault()
                  runSearch(query, activeFacet)
                },
              },
              el('input', {
                type: 'search',
                value: query,
                onChange: (e) => setQuery(e.target.value),
                placeholder: 'Search assets, columns, tags, or glossary terms…',
                className: 'flex-1 rounded-md border border-border-card bg-background px-3 py-1.5 text-sm',
              }),
              el(
                'button',
                {
                  type: 'submit',
                  className: 'rounded-md bg-foreground px-3 py-1.5 text-sm font-medium text-background',
                },
                'Search',
              ),
            ),
            el(
              'div',
              { className: 'flex flex-wrap gap-1.5' },
              pills.map((p) =>
                el(
                  'button',
                  {
                    key: p.key,
                    type: 'button',
                    onClick: () => {
                      const next = activeFacet === p.key ? '' : p.key
                      setActiveFacet(next)
                      runSearch(query, next)
                    },
                    className: `rounded-full border px-2.5 py-0.5 text-xs ${activeFacet === p.key ? 'border-foreground bg-foreground text-background' : 'border-border-card text-muted-foreground'}`,
                  },
                  p.label,
                ),
              ),
            ),
            el(
              'ul',
              { className: 'space-y-2' },
              (searchResult.items || []).map((item) =>
                el(
                  'li',
                  { key: item.id },
                  el(
                    'button',
                    {
                      type: 'button',
                      onClick: () => selectAsset(item.id),
                      className: `w-full rounded-lg border p-3 text-left ${selected && selected.id === item.id ? 'border-foreground bg-soft' : 'border-border-card'}`,
                    },
                    el(
                      'div',
                      { className: 'flex items-center justify-between' },
                      el('span', { className: 'font-medium' }, item.name),
                      el('span', { className: 'font-mono text-xs text-muted-foreground' }, item.kind),
                    ),
                    el('p', { className: 'truncate font-mono text-xs text-muted-foreground' }, item.urn),
                    item.description
                      ? el('p', { className: 'mt-1 text-sm text-muted-foreground' }, item.description)
                      : null,
                  ),
                ),
              ),
            ),
          ),
          el(
            'section',
            { className: 'rounded-lg border border-border-card p-4' },
            !selected
              ? el(
                  'p',
                  { className: 'text-sm text-muted-foreground' },
                  'Select an asset to inspect overview, schema, lineage, and history.',
                )
              : el(
                  'div',
                  { className: 'space-y-4' },
                  el(
                    'div',
                    null,
                    el('h2', { className: 'text-base font-semibold' }, selected.name),
                    el('p', { className: 'font-mono text-xs text-muted-foreground' }, selected.urn),
                  ),
                  el(
                    'div',
                    { className: 'flex gap-2 border-b border-border-card pb-2' },
                    ['overview', 'schema', 'lineage', 'history'].map((tab) =>
                      el(
                        'button',
                        {
                          key: tab,
                          type: 'button',
                          onClick: () => setDetailTab(tab),
                          className: `rounded px-2.5 py-1 text-xs font-medium capitalize ${detailTab === tab ? 'bg-foreground text-background' : 'text-muted-foreground'}`,
                        },
                        tab,
                      ),
                    ),
                  ),
                  detailTab === 'overview'
                    ? el(
                        'form',
                        { onSubmit: saveDescription, className: 'space-y-2 text-sm' },
                        el(
                          'label',
                          { className: 'block text-xs text-muted-foreground' },
                          `Description (${selected.description_source})`,
                        ),
                        el('textarea', {
                          rows: 3,
                          value: draftDesc,
                          onChange: (e) => setDraftDesc(e.target.value),
                          className: 'w-full rounded-md border border-border-card bg-background p-2 text-sm',
                        }),
                        el(
                          'div',
                          { className: 'flex items-center gap-2' },
                          el(
                            'button',
                            {
                              type: 'submit',
                              className: 'rounded-md bg-foreground px-3 py-1 text-xs font-medium text-background',
                            },
                            'Save description',
                          ),
                          saveMsg ? el('span', { className: 'text-xs text-muted-foreground' }, saveMsg) : null,
                        ),
                      )
                    : null,
                  detailTab === 'schema'
                    ? el(
                        'table',
                        { className: 'w-full text-left text-xs' },
                        el(
                          'tbody',
                          null,
                          (selected.columns || []).map((c) =>
                            el(
                              'tr',
                              { key: c.name, className: 'border-b border-border-card/50' },
                              el('td', { className: 'py-1.5 font-mono' }, c.name),
                              el('td', { className: 'py-1.5 font-mono' }, c.data_type),
                              el(
                                'td',
                                { className: 'py-1.5' },
                                [c.classification, c.masked_by ? `mask:${c.masked_by}` : null]
                                  .filter(Boolean)
                                  .join(' · ') || '—',
                              ),
                              el('td', { className: 'py-1.5 text-muted-foreground' }, c.description || '—'),
                            ),
                          ),
                        ),
                      )
                    : null,
                  detailTab === 'lineage'
                    ? el(
                        'div',
                        { className: 'space-y-2 text-xs' },
                        el(
                          'label',
                          { className: 'inline-flex items-center gap-2' },
                          el('input', {
                            type: 'checkbox',
                            checked: showColumns,
                            onChange: (e) => {
                              const next = e.target.checked
                              setShowColumns(next)
                              apiFetch(
                                `/api/v1/catalog/assets/${encodeURIComponent(selected.id)}/lineage?direction=both&depth=3&columns=${next ? 'true' : 'false'}`,
                              ).then(setLineage)
                            },
                          }),
                          'Show column-level lineage',
                        ),
                        ...(lineage && lineage.edges ? lineage.edges : []).map((edge) =>
                          el(
                            'div',
                            {
                              key: `${edge.upstream_id}-${edge.downstream_id}`,
                              className: 'rounded border border-border-card p-2 font-mono',
                            },
                            `${edge.upstream_urn} → ${edge.downstream_urn}`,
                            showColumns && edge.column_map
                              ? el('pre', { className: 'mt-1 text-[11px] text-muted-foreground' }, JSON.stringify(edge.column_map, null, 2))
                              : null,
                          ),
                        ),
                      )
                    : null,
                  detailTab === 'history'
                    ? el(
                        'ul',
                        { className: 'space-y-2 text-xs' },
                        changes.map((c) =>
                          el(
                            'li',
                            { key: c.id, className: 'flex justify-between rounded border border-border-card p-2' },
                            el('span', null, `${c.entity_type} ${c.action} by ${c.who}`),
                            el('span', { className: 'text-muted-foreground' }, c.created_at),
                          ),
                        ),
                      )
                    : null,
                ),
          ),
        ),
  )
}
