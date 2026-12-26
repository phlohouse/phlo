/**
 * phlo-catalog Observatory extension UI module.
 *
 * Self-contained React UI served dynamically by phlo-api at
 * /api/v1/extensions/catalog/assets/catalog.js and mounted inside
 * Observatory's generic /extensions/$name host route.
 */

const STYLES = `
.phlo-cat {
  display: flex;
  flex-direction: column;
  gap: 16px;
  color: var(--foreground, #111827);
  font-size: 13.5px;
}
.phlo-cat-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.phlo-cat-tabs {
  display: inline-flex;
  gap: 4px;
  padding: 3px;
  border-radius: 8px;
  border: 1px solid var(--border, #e5e7eb);
  background: var(--background, #f9fafb);
}
.phlo-cat-tab {
  border: none;
  background: transparent;
  color: var(--muted-foreground, #6b7280);
  padding: 5px 12px;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
}
.phlo-cat-tab[data-active="true"] {
  background: var(--foreground, #111827);
  color: var(--background, #ffffff);
}
.phlo-cat-split {
  display: grid;
  grid-template-columns: minmax(300px, 380px) minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}
@media (max-width: 960px) {
  .phlo-cat-split {
    grid-template-columns: 1fr;
  }
}
.phlo-cat-pane {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.phlo-cat-card {
  border: 1px solid var(--border, #e5e7eb);
  border-radius: 10px;
  background: var(--card, #ffffff);
  padding: 18px;
  min-width: 0;
}
.phlo-cat-search {
  display: flex;
  gap: 8px;
}
.phlo-cat-input {
  flex: 1;
  min-width: 0;
  border: 1px solid var(--border, #e5e7eb);
  border-radius: 8px;
  background: var(--background, #f9fafb);
  color: var(--foreground, #111827);
  padding: 7px 11px;
  font-size: 13px;
}
.phlo-cat-btn {
  border: 1px solid var(--border, #e5e7eb);
  border-radius: 8px;
  background: var(--card, #ffffff);
  color: var(--foreground, #111827);
  padding: 6px 12px;
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
}
.phlo-cat-btn-primary {
  border-color: var(--foreground, #111827);
  background: var(--foreground, #111827);
  color: var(--background, #ffffff);
}
.phlo-cat-facets {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.phlo-cat-pill {
  border: 1px solid var(--border, #e5e7eb);
  border-radius: 999px;
  background: transparent;
  color: var(--muted-foreground, #6b7280);
  padding: 2px 9px;
  font-size: 11.5px;
  cursor: pointer;
}
.phlo-cat-pill[data-active="true"] {
  border-color: var(--foreground, #111827);
  background: var(--foreground, #111827);
  color: var(--background, #ffffff);
}
.phlo-cat-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  list-style: none;
  margin: 0;
  padding: 0;
}
.phlo-cat-item {
  width: 100%;
  text-align: left;
  border: 1px solid var(--border, #e5e7eb);
  border-radius: 9px;
  background: var(--card, #ffffff);
  color: var(--foreground, #111827);
  padding: 11px 13px;
  cursor: pointer;
  transition: border-color 120ms ease, background 120ms ease;
}
.phlo-cat-item:hover {
  border-color: var(--muted-foreground, #9ca3af);
}
.phlo-cat-item[data-selected="true"] {
  border-color: var(--border-strong, var(--muted-foreground, #6b7280));
  background: var(--nav-on, var(--soft, rgba(128, 128, 128, 0.1)));
}
.phlo-cat-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.phlo-cat-mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11.5px;
}
.phlo-cat-muted {
  color: var(--muted-foreground, #6b7280);
}
.phlo-cat-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border-radius: 6px;
  border: 1px solid var(--border, #e5e7eb);
  padding: 2px 7px;
  font-size: 11.5px;
  font-weight: 500;
}
.phlo-cat-badge-pii {
  border-color: rgba(217, 119, 6, 0.4);
  background: rgba(217, 119, 6, 0.12);
  color: #d97706;
}
.phlo-cat-badge-mask {
  border-color: rgba(59, 130, 246, 0.4);
  background: rgba(59, 130, 246, 0.12);
  color: #3b82f6;
}
.phlo-cat-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  display: inline-block;
}
.phlo-cat-dot-ok { background: #16a34a; }
.phlo-cat-dot-warn { background: #d97706; }
.phlo-cat-dot-bad { background: #dc2626; }
.phlo-cat-dot-neutral { background: #9ca3af; }
.phlo-cat-meta-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--border, #e5e7eb);
  background: var(--background, #f9fafb);
}
@media (max-width: 640px) {
  .phlo-cat-meta-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.phlo-cat-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}
.phlo-cat-table th {
  text-align: left;
  font-weight: 600;
  font-size: 11.5px;
  text-transform: uppercase;
  letter-spacing: 0.03em;
  color: var(--muted-foreground, #6b7280);
  border-bottom: 1px solid var(--border, #e5e7eb);
  padding: 8px 10px;
}
.phlo-cat-table td {
  border-bottom: 1px solid var(--border, #e5e7eb);
  padding: 9px 10px;
  vertical-align: top;
}
.phlo-cat-dag {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  align-items: center;
}
@media (max-width: 768px) {
  .phlo-cat-dag {
    grid-template-columns: 1fr;
  }
}
.phlo-cat-dag-col {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.phlo-cat-dag-label {
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--muted-foreground, #6b7280);
}
.phlo-cat-dag-node {
  width: 100%;
  text-align: left;
  border: 1px solid var(--border, #e5e7eb);
  border-radius: 8px;
  background: var(--background, #f9fafb);
  color: var(--foreground, #111827);
  padding: 9px 11px;
  cursor: pointer;
}
.phlo-cat-dag-node[data-current="true"] {
  border: 2px solid var(--foreground, #111827);
  background: var(--card, #ffffff);
  cursor: default;
}
.phlo-cat-colmap {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.phlo-cat-section-title {
  font-size: 11.5px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--muted-foreground, #6b7280);
  margin-bottom: 6px;
}
`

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

function signalDotClass(status) {
  const s = String(status || '').toLowerCase()
  if (s === 'passing' || s === 'fresh' || s === 'success') return 'phlo-cat-dot phlo-cat-dot-ok'
  if (s === 'stale' || s === 'degraded' || s === 'warning') return 'phlo-cat-dot phlo-cat-dot-warn'
  if (s === 'failing' || s === 'failed' || s === 'error') return 'phlo-cat-dot phlo-cat-dot-bad'
  return 'phlo-cat-dot phlo-cat-dot-neutral'
}

function pluralize(count, singular, plural) {
  return `${count} ${count === 1 ? singular : plural}`
}

function formatTime(iso) {
  try {
    return new Date(iso).toLocaleString()
  } catch {
    return iso
  }
}

const NO_TERM = { name: '', definition: '', parentId: '' }

/** Every term of the glossary, with those that belong under others. */
function flattenTerms(nodes) {
  return nodes.flatMap((node) => [node.term, ...flattenTerms(node.children || [])])
}

export function CatalogExtensionPage() {
  const React = typeof globalThis !== 'undefined' ? globalThis.__phloReact : null
  if (!React) return 'React runtime is not available for phlo-catalog extension.'

  const { useCallback, useEffect, useRef, useState } = React
  const el = React.createElement

  const initialQ =
    typeof window !== 'undefined' && window.location.search
      ? new URLSearchParams(window.location.search).get('q') || ''
      : ''
  const [status, setStatus] = useState(null)
  const [view, setView] = useState('search')
  const [query, setQuery] = useState(initialQ)
  const [activeFacet, setActiveFacet] = useState('')
  const [searchResult, setSearchResult] = useState({ items: [], total: 0, facets: {} })
  const [terms, setTerms] = useState([])
  const [selectedTermId, setSelectedTermId] = useState(null)
  const [termAssets, setTermAssets] = useState([])
  const [selected, setSelected] = useState(null)
  const [detailTab, setDetailTab] = useState('overview')
  const [lineage, setLineage] = useState(null)
  const [showColumns, setShowColumns] = useState(true)
  const [changes, setChanges] = useState([])
  const [draftDesc, setDraftDesc] = useState('')
  const [editingCol, setEditingCol] = useState(null)
  const [draftColDesc, setDraftColDesc] = useState('')
  const [draftColClass, setDraftColClass] = useState('')
  const [draftColTags, setDraftColTags] = useState('')
  const [savingCol, setSavingCol] = useState(false)
  const [newTag, setNewTag] = useState('')
  const [newOwner, setNewOwner] = useState('')
  const [newOwnerRole, setNewOwnerRole] = useState('owner')
  const [saveMsg, setSaveMsg] = useState(null)
  const [newTerm, setNewTerm] = useState(NO_TERM)
  const [termMsg, setTermMsg] = useState(null)

  const runSearch = useCallback(async (q, facets) => {
    const params = new URLSearchParams({ limit: '50' })
    if (q.trim()) params.set('q', q.trim())
    if (facets) params.set('facets', facets)
    const data = await apiFetch(`/api/v1/catalog/assets?${params.toString()}`)
    setSearchResult(data)
    return data
  }, [])

  const selectAsset = useCallback(
    async (id, includeColumns = showColumns) => {
      setSaveMsg(null)
      const [detail, lin, hist] = await Promise.all([
        apiFetch(`/api/v1/catalog/assets/${encodeURIComponent(id)}`),
        apiFetch(
          `/api/v1/catalog/assets/${encodeURIComponent(id)}/lineage?direction=both&depth=3&columns=${includeColumns ? 'true' : 'false'}`,
        ),
        apiFetch(`/api/v1/catalog/changes?asset_id=${encodeURIComponent(id)}&limit=50`),
      ])
      setSelected(detail)
      setDraftDesc(detail.human_description || detail.description || '')
      setLineage(lin)
      setChanges(hist)
    },
    [showColumns],
  )
  const selectAssetRef = useRef(selectAsset)
  selectAssetRef.current = selectAsset

  useEffect(() => {
    let active = true
    apiFetch('/api/v1/catalog/status')
      .then(async (st) => {
        if (!active) return
        setStatus(st)
        if (st.enabled && st.status === 'ok') {
          const params = new URLSearchParams({ limit: '50' })
          if (initialQ.trim()) params.set('q', initialQ.trim())
          const [assets, termTree] = await Promise.all([
            apiFetch(`/api/v1/catalog/assets?${params.toString()}`),
            apiFetch('/api/v1/catalog/terms/tree'),
          ])
          if (!active) return
          setSearchResult(assets)
          setTerms(termTree)
          if (assets.items && assets.items.length > 0) {
            await selectAssetRef.current(assets.items[0].id, true)
          }
        }
      })
      .catch(() => {
        if (active) setStatus({ enabled: false, status: 'unavailable' })
      })
    return () => {
      active = false
    }
    // Loads once: toggling column lineage must not reset the selection.
  }, [])

  const saveDescription = async (event) => {
    event.preventDefault()
    if (!selected) return
    setSaveMsg('Saving…')
    try {
      const updated = await apiFetch(`/api/v1/catalog/assets/${encodeURIComponent(selected.id)}`, {
        method: 'PATCH',
        body: JSON.stringify({ description: draftDesc }),
      })
      setSelected(updated)
      setSaveMsg('Saved.')
      await Promise.all([
        runSearch(query, activeFacet),
        apiFetch(`/api/v1/catalog/changes?asset_id=${encodeURIComponent(selected.id)}&limit=50`).then(setChanges),
      ])
    } catch {
      setSaveMsg('Unable to save (check catalog.edit permission).')
    }
  }

  const saveColumnDescription = async (colName) => {
    if (!selected) return
    setSavingCol(true)
    try {
      const updated = await apiFetch(`/api/v1/catalog/assets/${encodeURIComponent(selected.id)}`, {
        method: 'PATCH',
        body: JSON.stringify({
          columns: [
            {
              name: colName,
              description: draftColDesc,
              classification: draftColClass.trim() || null,
              tags: draftColTags
                .split(',')
                .map((t) => t.trim())
                .filter(Boolean),
            },
          ],
        }),
      })
      setSelected(updated)
      setEditingCol(null)
      setDraftColDesc('')
      setDraftColClass('')
      setDraftColTags('')
      apiFetch(`/api/v1/catalog/changes?asset_id=${encodeURIComponent(selected.id)}&limit=50`)
        .then(setChanges)
        .catch(() => {})
    } finally {
      setSavingCol(false)
    }
  }

  const addTag = async (event) => {
    event.preventDefault()
    if (!selected || !newTag.trim()) return
    const current = (selected.tags || []).map((t) => t.name)
    const next = Array.from(new Set([...current, newTag.trim()]))
    const updated = await apiFetch(`/api/v1/catalog/assets/${encodeURIComponent(selected.id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ tag_names: next }),
    })
    setSelected(updated)
    setNewTag('')
    await runSearch(query, activeFacet)
  }

  const removeTag = async (tagName) => {
    if (!selected) return
    const next = (selected.tags || []).map((t) => t.name).filter((t) => t !== tagName)
    const updated = await apiFetch(`/api/v1/catalog/assets/${encodeURIComponent(selected.id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ tag_names: next }),
    })
    setSelected(updated)
    await runSearch(query, activeFacet)
  }

  const addOwner = async (event) => {
    event.preventDefault()
    if (!selected || !newOwner.trim()) return
    await apiFetch('/api/v1/catalog/owners', {
      method: 'POST',
      body: JSON.stringify({
        asset_id: selected.id,
        principal: newOwner.trim(),
        principal_type: 'user',
        role: newOwnerRole,
      }),
    })
    setNewOwner('')
    await selectAsset(selected.id)
  }

  const removeOwner = async (owner) => {
    if (!selected) return
    const params = new URLSearchParams({
      asset_id: selected.id,
      principal: owner.principal,
      role: owner.role,
    })
    await apiFetch(`/api/v1/catalog/owners?${params.toString()}`, { method: 'DELETE' })
    await selectAsset(selected.id)
  }

  const loadTerms = async () => setTerms(await apiFetch('/api/v1/catalog/terms/tree'))

  const setAssetTerms = async (names) => {
    setTermMsg(null)
    try {
      const updated = await apiFetch(`/api/v1/catalog/assets/${encodeURIComponent(selected.id)}`, {
        method: 'PATCH',
        body: JSON.stringify({ term_names: names }),
      })
      setSelected(updated)
      await Promise.all([loadTerms(), runSearch(query, activeFacet)])
      if (selectedTermId) await selectTerm(selectedTermId)
    } catch {
      setTermMsg('Unable to save (check catalog.edit permission).')
    }
  }

  const addTerm = async (event) => {
    event.preventDefault()
    const name = newTerm.name.trim()
    if (!name) return
    setTermMsg(null)
    if (flattenTerms(terms).some((term) => term.name.toLowerCase() === name.toLowerCase())) {
      setTermMsg(`The glossary has "${name}" already.`)
      return
    }
    try {
      const created = await apiFetch('/api/v1/catalog/terms', {
        method: 'POST',
        body: JSON.stringify({
          name,
          definition: newTerm.definition.trim(),
          parent_id: newTerm.parentId || null,
        }),
      })
      setNewTerm(NO_TERM)
      await loadTerms()
      await selectTerm(created.id)
    } catch {
      setTermMsg('Unable to add the term (check catalog.edit permission).')
    }
  }

  const removeTerm = async (termId) => {
    setTermMsg(null)
    try {
      await apiFetch(`/api/v1/catalog/terms/${encodeURIComponent(termId)}`, { method: 'DELETE' })
      setSelectedTermId(null)
      setTermAssets([])
      await loadTerms()
    } catch {
      setTermMsg('Unable to remove the term (check catalog.edit permission).')
    }
  }

  const selectTerm = async (termId) => {
    setSelectedTermId(termId)
    const assets = await apiFetch(`/api/v1/catalog/terms/${encodeURIComponent(termId)}/assets`)
    setTermAssets(assets)
  }

  if (!status) {
    return el('p', { className: 'phlo-cat-muted' }, 'Connecting to phlo-catalog…')
  }

  if (!status.enabled || status.status !== 'ok') {
    return el(
      'div',
      { className: 'phlo-cat' },
      el('style', null, STYLES),
      el(
        'div',
        { className: 'phlo-cat-card', style: { maxWidth: '520px' } },
        el('strong', null, `Catalogue service is ${status.status}`),
        el(
          'p',
          { className: 'phlo-cat-muted', style: { marginTop: '8px' } },
          'Enable the catalogue service with `phlo services add catalog` and set PHLO_CATALOG_URL.',
        ),
      ),
    )
  }

  const facets = searchResult.facets || {}
  const pills = [
    ...(facets.kind || []).map((b) => ({ key: `kind:${b.value}`, label: `${b.value} (${b.count})` })),
    ...(facets.engine || []).map((b) => ({ key: `engine:${b.value}`, label: `${b.value} (${b.count})` })),
    ...(facets.quality_status || []).map((b) => ({
      key: `quality:${b.value}`,
      label: `quality:${b.value} (${b.count})`,
    })),
    ...(facets.freshness || []).map((b) => ({
      key: `freshness:${b.value}`,
      label: `freshness:${b.value} (${b.count})`,
    })),
    ...(facets.classification || []).map((b) => ({
      key: `classification:${b.value}`,
      label: `${b.value} (${b.count})`,
    })),
  ]

  const assetTermIds = new Set(((selected && selected.terms) || []).map((term) => term.id))
  const freeTerms = flattenTerms(terms).filter((term) => !assetTermIds.has(term.id))

  const renderTermTree = (nodes, depth = 0) =>
    el(
      'div',
      { style: { display: 'flex', flexDirection: 'column', gap: '8px', paddingLeft: depth ? '18px' : '0' } },
      nodes.map((node) => {
        const isSelected = selectedTermId === node.term.id
        return el(
          'div',
          { key: node.term.id, style: { display: 'flex', flexDirection: 'column', gap: '8px' } },
          el(
            'button',
            {
              type: 'button',
              onClick: () => selectTerm(node.term.id),
              className: 'phlo-cat-item',
              'data-selected': String(isSelected),
            },
            el(
              'div',
              { className: 'phlo-cat-row' },
              el('strong', null, node.term.name),
              el(
                'span',
                { className: 'phlo-cat-badge' },
                pluralize(node.asset_count, 'asset', 'assets'),
              ),
            ),
            node.term.definition
              ? el('p', { className: 'phlo-cat-muted', style: { margin: '4px 0 0' } }, node.term.definition)
              : null,
            node.term.synonyms && node.term.synonyms.length
              ? el(
                  'div',
                  { className: 'phlo-cat-facets', style: { marginTop: '6px' } },
                  node.term.synonyms.map((syn) =>
                    el('span', { key: syn, className: 'phlo-cat-badge' }, `aka ${syn}`),
                  ),
                )
              : null,
          ),
          node.children && node.children.length ? renderTermTree(node.children, depth + 1) : null,
        )
      }),
    )

  const renderLineageTab = () => {
    const nodes = (lineage && lineage.nodes) || []
    const edges = (lineage && lineage.edges) || []
    const upstreams = nodes.filter((n) => n.depth < 0).sort((a, b) => a.depth - b.depth)
    const current = nodes.find((n) => n.id === selected.id)
    const downstreams = nodes.filter((n) => n.depth > 0).sort((a, b) => a.depth - b.depth)

    const nodeCard = (n, isCurrent) =>
      el(
        'button',
        {
          key: n.id,
          type: 'button',
          className: 'phlo-cat-dag-node',
          'data-current': String(isCurrent),
          onClick: isCurrent ? undefined : () => selectAsset(n.id),
        },
        el(
          'div',
          { className: 'phlo-cat-row' },
          el('strong', null, n.name),
          el('span', { className: 'phlo-cat-badge phlo-cat-mono' }, n.kind),
        ),
        el('div', { className: 'phlo-cat-mono phlo-cat-muted', style: { marginTop: '3px', wordBreak: 'break-all' } }, n.urn),
      )

    return el(
      'div',
      { style: { display: 'flex', flexDirection: 'column', gap: '16px' } },
      el(
        'label',
        { style: { display: 'inline-flex', alignItems: 'center', gap: '8px', fontSize: '12.5px', cursor: 'pointer' } },
        el('input', {
          type: 'checkbox',
          checked: showColumns,
          onChange: (e) => {
            const next = e.target.checked
            setShowColumns(next)
            selectAsset(selected.id, next)
          },
        }),
        'Show column-level lineage mappings',
      ),
      el(
        'div',
        { className: 'phlo-cat-dag' },
        el(
          'div',
          { className: 'phlo-cat-dag-col' },
          el('div', { className: 'phlo-cat-dag-label' }, `Upstream (${upstreams.length})`),
          upstreams.length
            ? upstreams.map((n) => nodeCard(n, false))
            : el('div', { className: 'phlo-cat-muted', style: { fontSize: '12px' } }, 'No upstream assets'),
        ),
        el(
          'div',
          { className: 'phlo-cat-dag-col' },
          el('div', { className: 'phlo-cat-dag-label' }, 'Selected Asset'),
          current ? nodeCard(current, true) : null,
        ),
        el(
          'div',
          { className: 'phlo-cat-dag-col' },
          el('div', { className: 'phlo-cat-dag-label' }, `Downstream (${downstreams.length})`),
          downstreams.length
            ? downstreams.map((n) => nodeCard(n, false))
            : el('div', { className: 'phlo-cat-muted', style: { fontSize: '12px' } }, 'No downstream assets'),
        ),
      ),
      showColumns && edges.some((e) => e.column_map && Object.keys(e.column_map).length > 0)
        ? el(
            'div',
            null,
            el('div', { className: 'phlo-cat-section-title' }, 'Column Lineage Mappings'),
            el(
              'div',
              { style: { display: 'flex', flexDirection: 'column', gap: '8px' } },
              edges
                .filter((e) => e.column_map && Object.keys(e.column_map).length > 0)
                .map((edge) =>
                  el(
                    'div',
                    {
                      key: `${edge.upstream_id}-${edge.downstream_id}`,
                      style: {
                        border: '1px solid var(--border, #e5e7eb)',
                        borderRadius: '8px',
                        padding: '10px 12px',
                      },
                    },
                    el(
                      'div',
                      { className: 'phlo-cat-mono phlo-cat-muted' },
                      `${edge.upstream_urn} → ${edge.downstream_urn} (${edge.source})`,
                    ),
                    el(
                      'div',
                      { className: 'phlo-cat-colmap' },
                      Object.entries(edge.column_map).map(([targetCol, sourceCols]) =>
                        el(
                          'span',
                          { key: targetCol, className: 'phlo-cat-badge phlo-cat-mono' },
                          `${sourceCols.join(', ')} → ${targetCol}`,
                        ),
                      ),
                    ),
                  ),
                ),
            ),
          )
        : null,
    )
  }

  const renderOverviewTab = () =>
    el(
      'div',
      { style: { display: 'flex', flexDirection: 'column', gap: '16px' } },
      // Signals strip
      selected.signals && selected.signals.length
        ? el(
            'div',
            null,
            el('div', { className: 'phlo-cat-section-title' }, 'Operational Signals'),
            el(
              'div',
              { className: 'phlo-cat-facets' },
              selected.signals.map((sig) =>
                el(
                  'span',
                  { key: sig.kind, className: 'phlo-cat-badge' },
                  el('span', { className: signalDotClass(sig.status) }),
                  `${sig.kind}: ${sig.status}`,
                ),
              ),
            ),
          )
        : null,
      // Technical metadata strip
      el(
        'div',
        { className: 'phlo-cat-meta-grid' },
        el('div', null, el('div', { className: 'phlo-cat-section-title' }, 'Engine'), el('div', null, selected.engine || '—')),
        el('div', null, el('div', { className: 'phlo-cat-section-title' }, 'Store'), el('div', null, selected.store || '—')),
        el('div', null, el('div', { className: 'phlo-cat-section-title' }, 'Namespace'), el('div', { className: 'phlo-cat-mono' }, selected.namespace || '—')),
        el('div', null, el('div', { className: 'phlo-cat-section-title' }, 'Schema'), el('div', { className: 'phlo-cat-mono' }, selected.schema_version || '—')),
        el('div', null, el('div', { className: 'phlo-cat-section-title' }, 'Owner in code'), el('div', null, (selected.metadata && selected.metadata.owner) || '—')),
        el('div', null, el('div', { className: 'phlo-cat-section-title' }, 'Layer'), el('div', null, (selected.metadata && selected.metadata.layer) || '—')),
      ),
      // Description editor
      el(
        'form',
        { onSubmit: saveDescription, style: { display: 'flex', flexDirection: 'column', gap: '8px' } },
        el(
          'div',
          { className: 'phlo-cat-row' },
          el('label', { className: 'phlo-cat-section-title', style: { marginBottom: 0 } }, 'Description'),
          el(
            'span',
            { className: 'phlo-cat-badge' },
            selected.description_source === 'human'
              ? 'Human override'
              : selected.description_source === 'technical'
                ? 'Technical (pushed)'
                : 'Undocumented',
          ),
        ),
        el('textarea', {
          rows: 3,
          value: draftDesc,
          onChange: (e) => setDraftDesc(e.target.value),
          className: 'phlo-cat-input',
          style: { resize: 'vertical' },
        }),
        selected.human_description && selected.technical_description
          ? el(
              'div',
              { className: 'phlo-cat-muted', style: { fontSize: '12px' } },
              `Technical source: "${selected.technical_description}"`,
            )
          : null,
        el(
          'div',
          { style: { display: 'flex', alignItems: 'center', gap: '10px' } },
          el('button', { type: 'submit', className: 'phlo-cat-btn phlo-cat-btn-primary' }, 'Save description'),
          saveMsg ? el('span', { className: 'phlo-cat-muted', style: { fontSize: '12px' } }, saveMsg) : null,
        ),
      ),
      // Owners (inline add/remove)
      el(
        'div',
        null,
        el('div', { className: 'phlo-cat-section-title' }, 'Owners'),
        el(
          'div',
          { className: 'phlo-cat-facets', style: { marginBottom: '8px' } },
          (selected.owners || []).length
            ? selected.owners.map((o) =>
                el(
                  'span',
                  { key: `${o.principal}:${o.role}`, className: 'phlo-cat-badge' },
                  `${o.principal} (${o.role})`,
                  el(
                    'button',
                    {
                      type: 'button',
                      onClick: () => removeOwner(o),
                      'aria-label': `Remove ${o.principal}`,
                      style: { border: 'none', background: 'transparent', cursor: 'pointer', color: 'inherit', padding: '0 2px' },
                    },
                    '×',
                  ),
                ),
              )
            : el('span', { className: 'phlo-cat-muted', style: { fontSize: '12px' } }, 'No owners assigned'),
        ),
        el(
          'form',
          { onSubmit: addOwner, style: { display: 'flex', gap: '6px' } },
          el('input', {
            value: newOwner,
            onChange: (e) => setNewOwner(e.target.value),
            placeholder: 'Add owner (user or group)…',
            className: 'phlo-cat-input',
          }),
          el(
            'select',
            {
              value: newOwnerRole,
              onChange: (e) => setNewOwnerRole(e.target.value),
              className: 'phlo-cat-input',
              style: { flex: '0 0 auto', width: '110px' },
            },
            el('option', { value: 'owner' }, 'owner'),
            el('option', { value: 'steward' }, 'steward'),
            el('option', { value: 'expert' }, 'expert'),
          ),
          el('button', { type: 'submit', className: 'phlo-cat-btn' }, 'Add'),
        ),
      ),
      // Tags (inline add/remove)
      el(
        'div',
        null,
        el('div', { className: 'phlo-cat-section-title' }, 'Tags'),
        el(
          'div',
          { className: 'phlo-cat-facets', style: { marginBottom: '8px' } },
          (selected.tags || []).length
            ? selected.tags.map((t) =>
                el(
                  'span',
                  { key: t.id, className: 'phlo-cat-badge' },
                  `#${t.name}`,
                  el(
                    'button',
                    {
                      type: 'button',
                      onClick: () => removeTag(t.name),
                      'aria-label': `Remove tag ${t.name}`,
                      style: { border: 'none', background: 'transparent', cursor: 'pointer', color: 'inherit', padding: '0 2px' },
                    },
                    '×',
                  ),
                ),
              )
            : el('span', { className: 'phlo-cat-muted', style: { fontSize: '12px' } }, 'No tags'),
        ),
        el(
          'form',
          { onSubmit: addTag, style: { display: 'flex', gap: '6px' } },
          el('input', {
            value: newTag,
            onChange: (e) => setNewTag(e.target.value),
            placeholder: 'Add tag…',
            className: 'phlo-cat-input',
          }),
          el('button', { type: 'submit', className: 'phlo-cat-btn' }, 'Add tag'),
        ),
      ),
      // Glossary terms (inline add/remove)
      el(
        'div',
        null,
        el('div', { className: 'phlo-cat-section-title' }, 'Glossary terms'),
        el(
          'div',
          { className: 'phlo-cat-facets', style: { marginBottom: '8px' } },
          (selected.terms || []).length
            ? selected.terms.map((tm) =>
                el(
                  'span',
                  { key: tm.id, className: 'phlo-cat-badge' },
                  el(
                    'button',
                    {
                      type: 'button',
                      title: tm.definition || undefined,
                      onClick: () => {
                        setView('glossary')
                        selectTerm(tm.id)
                      },
                      style: { border: 'none', background: 'transparent', cursor: 'pointer', color: 'inherit', font: 'inherit', padding: 0 },
                    },
                    tm.name,
                  ),
                  el(
                    'button',
                    {
                      type: 'button',
                      onClick: () =>
                        setAssetTerms(selected.terms.filter((t) => t.id !== tm.id).map((t) => t.name)),
                      'aria-label': `Remove term ${tm.name}`,
                      style: { border: 'none', background: 'transparent', cursor: 'pointer', color: 'inherit', padding: '0 2px' },
                    },
                    '×',
                  ),
                ),
              )
            : el('span', { className: 'phlo-cat-muted', style: { fontSize: '12px' } }, 'No terms'),
        ),
        freeTerms.length
          ? el(
              'select',
              {
                value: '',
                'aria-label': 'Add a glossary term',
                onChange: (e) =>
                  setAssetTerms([...(selected.terms || []).map((t) => t.name), e.target.value]),
                className: 'phlo-cat-input',
              },
              el('option', { value: '', disabled: true }, 'Add term…'),
              freeTerms.map((term) => el('option', { key: term.id, value: term.name }, term.name)),
            )
          : terms.length
            ? null
            : el(
                'button',
                { type: 'button', className: 'phlo-cat-btn', onClick: () => setView('glossary') },
                'Write the first term',
              ),
        termMsg ? el('p', { role: 'alert', className: 'phlo-cat-muted', style: { fontSize: '12px' } }, termMsg) : null,
      ),
    )

  return el(
    'div',
    { className: 'phlo-cat' },
    el('style', null, STYLES),
    el(
      'div',
      { className: 'phlo-cat-bar' },
      el(
        'div',
        { className: 'phlo-cat-tabs', role: 'tablist', 'aria-label': 'Catalogue views' },
        el(
          'button',
          {
            type: 'button',
            role: 'tab',
            className: 'phlo-cat-tab',
            'data-active': String(view === 'search'),
            onClick: () => setView('search'),
          },
          `Assets (${searchResult.total})`,
        ),
        el(
          'button',
          {
            type: 'button',
            role: 'tab',
            className: 'phlo-cat-tab',
            'data-active': String(view === 'glossary'),
            onClick: () => setView('glossary'),
          },
          `Glossary (${flattenTerms(terms).length})`,
        ),
      ),
    ),
    view === 'glossary'
      ? el(
          'div',
          { className: 'phlo-cat-split' },
          el(
            'div',
            { className: 'phlo-cat-pane' },
            terms.length
              ? renderTermTree(terms)
              : el(
                  'p',
                  { className: 'phlo-cat-muted' },
                  'No terms yet. A term says what a word means here, such as revenue, and which tables hold it.',
                ),
            el(
              'form',
              { onSubmit: addTerm, className: 'phlo-cat-card', style: { display: 'flex', flexDirection: 'column', gap: '8px' } },
              el('div', { className: 'phlo-cat-section-title', style: { marginBottom: 0 } }, 'New term'),
              el('input', {
                value: newTerm.name,
                onChange: (e) => setNewTerm({ ...newTerm, name: e.target.value }),
                placeholder: 'Term',
                'aria-label': 'Term',
                className: 'phlo-cat-input',
                style: { flex: 'none' },
              }),
              el('textarea', {
                rows: 2,
                value: newTerm.definition,
                onChange: (e) => setNewTerm({ ...newTerm, definition: e.target.value }),
                placeholder: 'What it means',
                'aria-label': 'What it means',
                className: 'phlo-cat-input',
                style: { flex: 'none', resize: 'vertical' },
              }),
              terms.length
                ? el(
                    'select',
                    {
                      value: newTerm.parentId,
                      'aria-label': 'Belongs under',
                      onChange: (e) => setNewTerm({ ...newTerm, parentId: e.target.value }),
                      className: 'phlo-cat-input',
                      style: { flex: 'none' },
                    },
                    el('option', { value: '' }, 'Belongs under no other term'),
                    flattenTerms(terms).map((term) =>
                      el('option', { key: term.id, value: term.id }, `Belongs under ${term.name}`),
                    ),
                  )
                : null,
              el(
                'button',
                { type: 'submit', className: 'phlo-cat-btn phlo-cat-btn-primary', style: { alignSelf: 'flex-start' } },
                'Add term',
              ),
              termMsg ? el('p', { role: 'alert', className: 'phlo-cat-muted', style: { fontSize: '12px', margin: 0 } }, termMsg) : null,
            ),
          ),
          el(
            'div',
            { className: 'phlo-cat-card' },
            !selectedTermId
              ? el('p', { className: 'phlo-cat-muted' }, 'Select a glossary term to see its linked assets.')
              : el(
                  'div',
                  { style: { display: 'flex', flexDirection: 'column', gap: '10px' } },
                  el('div', { className: 'phlo-cat-section-title' }, `Linked Assets (${termAssets.length})`),
                  termAssets.length
                    ? el(
                        'ul',
                        { className: 'phlo-cat-list' },
                        termAssets.map((a) =>
                          el(
                            'li',
                            { key: a.id },
                            el(
                              'button',
                              {
                                type: 'button',
                                className: 'phlo-cat-item',
                                onClick: () => {
                                  setView('search')
                                  selectAsset(a.id)
                                },
                              },
                              el(
                                'div',
                                { className: 'phlo-cat-row' },
                                el('strong', null, a.name),
                                el('span', { className: 'phlo-cat-badge phlo-cat-mono' }, a.kind),
                              ),
                              el('div', { className: 'phlo-cat-mono phlo-cat-muted' }, a.urn),
                            ),
                          ),
                        ),
                      )
                    : el(
                        'div',
                        { style: { display: 'flex', flexDirection: 'column', gap: '10px', alignItems: 'flex-start' } },
                        el(
                          'p',
                          { className: 'phlo-cat-muted', style: { margin: 0 } },
                          'No assets linked to this term yet. Open one under Assets and choose the term there.',
                        ),
                        el(
                          'button',
                          { type: 'button', className: 'phlo-cat-btn', onClick: () => removeTerm(selectedTermId) },
                          'Remove term',
                        ),
                      ),
                ),
          ),
        )
      : el(
          'div',
          { className: 'phlo-cat-split' },
          // Left pane: search + facets + asset list
          el(
            'div',
            { className: 'phlo-cat-pane' },
            el(
              'form',
              {
                className: 'phlo-cat-search',
                onSubmit: (e) => {
                  e.preventDefault()
                  runSearch(query, activeFacet)
                },
              },
              el('input', {
                type: 'search',
                value: query,
                onChange: (e) => setQuery(e.target.value),
                placeholder: 'Search assets, columns, tags, terms…',
                'aria-label': 'Search catalogue',
                className: 'phlo-cat-input',
              }),
              el('button', { type: 'submit', className: 'phlo-cat-btn phlo-cat-btn-primary' }, 'Search'),
            ),
            el(
              'div',
              { className: 'phlo-cat-facets' },
              pills.map((p) =>
                el(
                  'button',
                  {
                    key: p.key,
                    type: 'button',
                    className: 'phlo-cat-pill',
                    'data-active': String(activeFacet === p.key),
                    onClick: () => {
                      const next = activeFacet === p.key ? '' : p.key
                      setActiveFacet(next)
                      runSearch(query, next)
                    },
                  },
                  p.label,
                ),
              ),
            ),
            el(
              'ul',
              { className: 'phlo-cat-list' },
              (searchResult.items || []).map((item) =>
                el(
                  'li',
                  { key: item.id },
                  el(
                    'button',
                    {
                      type: 'button',
                      className: 'phlo-cat-item',
                      'data-selected': String(Boolean(selected && selected.id === item.id)),
                      onClick: () => selectAsset(item.id),
                    },
                    el(
                      'div',
                      { className: 'phlo-cat-row' },
                      el('strong', null, item.name),
                      el('span', { className: 'phlo-cat-badge phlo-cat-mono' }, item.kind),
                    ),
                    el(
                      'div',
                      { className: 'phlo-cat-mono phlo-cat-muted', style: { marginTop: '2px', overflow: 'hidden', textOverflow: 'ellipsis' } },
                      item.urn,
                    ),
                    item.description
                      ? el('p', { className: 'phlo-cat-muted', style: { margin: '6px 0 0', fontSize: '12.5px' } }, item.description)
                      : null,
                    item.quality_status || item.freshness_status
                      ? el(
                          'div',
                          { className: 'phlo-cat-facets', style: { marginTop: '8px' } },
                          item.quality_status
                            ? el(
                                'span',
                                { className: 'phlo-cat-badge' },
                                el('span', { className: signalDotClass(item.quality_status) }),
                                `quality:${item.quality_status}`,
                              )
                            : null,
                          item.freshness_status
                            ? el(
                                'span',
                                { className: 'phlo-cat-badge' },
                                el('span', { className: signalDotClass(item.freshness_status) }),
                                `freshness:${item.freshness_status}`,
                              )
                            : null,
                        )
                      : null,
                  ),
                ),
              ),
            ),
          ),
          // Right pane: Asset detail workspace
          el(
            'div',
            { className: 'phlo-cat-card' },
            !selected
              ? el('p', { className: 'phlo-cat-muted' }, 'Select an asset to inspect overview, schema, lineage, and history.')
              : el(
                  'div',
                  { style: { display: 'flex', flexDirection: 'column', gap: '16px' } },
                  el(
                    'div',
                    { className: 'phlo-cat-row' },
                    el(
                      'div',
                      null,
                      el('h2', { style: { margin: 0, fontSize: '17px', fontWeight: 600 } }, selected.name),
                      el('div', { className: 'phlo-cat-mono phlo-cat-muted', style: { marginTop: '2px' } }, selected.urn),
                    ),
                    el(
                      'div',
                      { style: { display: 'flex', alignItems: 'center', gap: '8px' } },
                      selected.urn && selected.urn.startsWith('phlo:')
                        ? el(
                            'a',
                            {
                              href: `/assets?q=${encodeURIComponent(selected.name)}${
                                typeof window !== 'undefined' && window.location.search
                                  ? `&${new URLSearchParams(window.location.search).get('env') ? `env=${encodeURIComponent(new URLSearchParams(window.location.search).get('env'))}` : ''}`
                                  : ''
                              }`,
                              className: 'phlo-cat-btn',
                              style: { textDecoration: 'none', fontSize: '12px', padding: '5px 10px' },
                            },
                            'Open in Tables ↗',
                          )
                        : null,
                      el('span', { className: 'phlo-cat-badge phlo-cat-mono' }, selected.kind),
                    ),
                  ),
                  el(
                    'div',
                    { className: 'phlo-cat-tabs', role: 'tablist' },
                    [
                      ['overview', 'Overview'],
                      ['schema', `Schema (${(selected.columns || []).length})`],
                      ['lineage', `Lineage (${(lineage && lineage.edges ? lineage.edges.length : 0)})`],
                      ['history', `History (${changes.length})`],
                    ].map(([id, label]) =>
                      el(
                        'button',
                        {
                          key: id,
                          type: 'button',
                          role: 'tab',
                          className: 'phlo-cat-tab',
                          'data-active': String(detailTab === id),
                          onClick: () => setDetailTab(id),
                        },
                        label,
                      ),
                    ),
                  ),
                  detailTab === 'overview' ? renderOverviewTab() : null,
                  detailTab === 'schema'
                    ? el(
                        'table',
                        { className: 'phlo-cat-table' },
                        el(
                          'thead',
                          null,
                          el(
                            'tr',
                            null,
                            el('th', null, 'Column'),
                            el('th', null, 'Type'),
                            el('th', null, 'Classification & Policy'),
                            el('th', null, 'Description'),
                          ),
                        ),
                        el(
                          'tbody',
                          null,
                          (selected.columns || []).map((c) =>
                            el(
                              'tr',
                              { key: c.name },
                              el(
                                'td',
                                { className: 'phlo-cat-mono' },
                                c.name,
                                !c.nullable ? el('span', { className: 'phlo-cat-muted', style: { marginLeft: '6px' } }, 'NOT NULL') : null,
                              ),
                              el('td', { className: 'phlo-cat-mono phlo-cat-muted' }, c.data_type),
                              el(
                                'td',
                                null,
                                el(
                                  'div',
                                  { className: 'phlo-cat-facets' },
                                  c.classification
                                    ? el('span', { className: 'phlo-cat-badge phlo-cat-badge-pii' }, c.classification.toUpperCase())
                                    : null,
                                  c.masked_by
                                    ? el('span', { className: 'phlo-cat-badge phlo-cat-badge-mask phlo-cat-mono' }, `mask:${c.masked_by}`)
                                    : null,
                                  ...(c.tags || []).map((t) => el('span', { key: `tag:${t}`, className: 'phlo-cat-badge' }, t)),
                                  !c.classification && !c.masked_by && !(c.tags || []).length
                                    ? el('span', { className: 'phlo-cat-muted' }, '—')
                                    : null,
                                ),
                              ),
                              el(
                                'td',
                                null,
                                editingCol === c.name
                                  ? el(
                                      'div',
                                      { style: { display: 'flex', flexWrap: 'wrap', gap: '6px', alignItems: 'center', minWidth: '260px' } },
                                      el('input', {
                                        className: 'phlo-cat-input',
                                        style: { padding: '4px 8px', fontSize: '12px', flex: '1 1 100%' },
                                        value: draftColDesc,
                                        placeholder: 'Column description…',
                                        onChange: (e) => setDraftColDesc(e.target.value),
                                      }),
                                      el('input', {
                                        className: 'phlo-cat-input',
                                        style: { padding: '4px 8px', fontSize: '12px', flex: '1 1 90px' },
                                        value: draftColClass,
                                        placeholder: 'Classification',
                                        'aria-label': 'Classification',
                                        onChange: (e) => setDraftColClass(e.target.value),
                                      }),
                                      el('input', {
                                        className: 'phlo-cat-input',
                                        style: { padding: '4px 8px', fontSize: '12px', flex: '2 1 140px' },
                                        value: draftColTags,
                                        placeholder: 'Tags, comma separated',
                                        'aria-label': 'Tags',
                                        onChange: (e) => setDraftColTags(e.target.value),
                                      }),
                                      el(
                                        'button',
                                        {
                                          type: 'button',
                                          className: 'phlo-cat-btn phlo-cat-btn-primary',
                                          style: { padding: '4px 9px', fontSize: '12px' },
                                          disabled: savingCol,
                                          onClick: () => saveColumnDescription(c.name),
                                        },
                                        savingCol ? '…' : 'Save',
                                      ),
                                      el(
                                        'button',
                                        {
                                          type: 'button',
                                          className: 'phlo-cat-btn',
                                          style: { padding: '4px 9px', fontSize: '12px' },
                                          onClick: () => {
                                            setEditingCol(null)
                                            setDraftColDesc('')
                                            setDraftColClass('')
                                            setDraftColTags('')
                                          },
                                        },
                                        'Cancel',
                                      ),
                                    )
                                  : el(
                                      'div',
                                      { className: 'phlo-cat-row', style: { gap: '8px' } },
                                      el(
                                        'span',
                                        { className: c.description ? '' : 'phlo-cat-muted' },
                                        c.description || '—',
                                      ),
                                      el(
                                        'button',
                                        {
                                          type: 'button',
                                          className: 'phlo-cat-btn',
                                          style: { padding: '2px 8px', fontSize: '11.5px', flexShrink: 0 },
                                          onClick: () => {
                                            setEditingCol(c.name)
                                            setDraftColDesc(c.human_description || c.description || '')
                                            setDraftColClass(c.human_classification || '')
                                            setDraftColTags((c.human_tags || []).join(', '))
                                          },
                                        },
                                        'Edit',
                                      ),
                                    ),
                              ),
                            ),
                          ),
                        ),
                      )
                    : null,
                  detailTab === 'lineage' ? renderLineageTab() : null,
                  detailTab === 'history'
                    ? el(
                        'ul',
                        { className: 'phlo-cat-list' },
                        changes.length
                          ? changes.map((c) =>
                              el(
                                'li',
                                {
                                  key: c.id,
                                  className: 'phlo-cat-row',
                                  style: {
                                    border: '1px solid var(--border, #e5e7eb)',
                                    borderRadius: '8px',
                                    padding: '9px 12px',
                                    fontSize: '12.5px',
                                  },
                                },
                                el(
                                  'div',
                                  { style: { display: 'flex', alignItems: 'center', gap: '8px' } },
                                  el('span', { className: 'phlo-cat-badge' }, c.action),
                                  el('strong', null, c.entity_type),
                                  el('span', { className: 'phlo-cat-muted' }, `by ${c.who}`),
                                ),
                                el('span', { className: 'phlo-cat-muted', style: { fontSize: '11.5px' } }, formatTime(c.created_at)),
                              ),
                            )
                          : el('li', { className: 'phlo-cat-muted' }, 'No change history recorded.'),
                      )
                    : null,
                ),
          ),
        ),
  )
}

/** Extension slot button rendered inside Observatory's asset detail header. */
export function CatalogAssetActionSlot({ asset, env }) {
  const React = typeof globalThis !== 'undefined' ? globalThis.__phloReact : null
  if (!React) return null
  const el = React.createElement
  const target = (asset && (asset.relation || asset.id)) || ''
  const params = new URLSearchParams()
  if (env) params.set('env', String(env))
  if (target) params.set('q', String(target))
  const href = `/extensions/catalog?${params.toString()}`
  return el(
    'a',
    {
      href,
      style: {
        display: 'inline-flex',
        alignItems: 'center',
        gap: '6px',
        height: '32px',
        padding: '0 12px',
        borderRadius: '8px',
        border: '1px solid var(--border, #e5e7eb)',
        background: 'var(--card, transparent)',
        color: 'var(--foreground, inherit)',
        fontSize: '13px',
        fontWeight: 500,
        textDecoration: 'none',
        whiteSpace: 'nowrap',
      },
    },
    'Catalogue ↗',
  )
}

/** Extension settings panel rendered inside Observatory Settings. */
export function CatalogSettingsPanel({ env }) {
  const React = typeof globalThis !== 'undefined' ? globalThis.__phloReact : null
  if (!React) return null
  const { useEffect, useState } = React
  const el = React.createElement
  const [info, setInfo] = useState(null)

  useEffect(() => {
    let active = true
    Promise.all([
      apiFetch('/api/v1/catalog/status').catch(() => null),
      apiFetch('/api/v1/catalog/assets?limit=1').catch(() => null),
    ]).then(([st, assets]) => {
      if (!active) return
      setInfo({ status: st, total: assets && typeof assets.total === 'number' ? assets.total : null })
    })
    return () => {
      active = false
    }
  }, [])

  const healthy = Boolean(info && info.status && info.status.enabled && info.status.status === 'ok')
  const href = env ? `/extensions/catalog?env=${encodeURIComponent(env)}` : '/extensions/catalog'

  return el(
    'section',
    {
      style: {
        border: '1px solid var(--border-card, var(--border, #e5e7eb))',
        borderRadius: '12px',
        background: 'var(--card, transparent)',
        padding: '16px 20px',
        display: 'flex',
        flexDirection: 'column',
        gap: '10px',
      },
    },
    el(
      'div',
      { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px' } },
      el(
        'div',
        null,
        el('div', { style: { fontSize: '14px', fontWeight: 600 } }, 'Catalogue service'),
        el(
          'div',
          { style: { fontSize: '13px', color: 'var(--muted-foreground, #6b7280)', marginTop: '2px' } },
          'Live status from phlo-catalog extension.',
        ),
      ),
      el(
        'a',
        {
          href,
          style: {
            border: '1px solid var(--border, #e5e7eb)',
            borderRadius: '8px',
            padding: '6px 12px',
            fontSize: '13px',
            fontWeight: 500,
            color: 'var(--foreground, inherit)',
            textDecoration: 'none',
          },
        },
        'Open Catalogue ↗',
      ),
    ),
    el(
      'div',
      { style: { display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '10px' } },
      el(
        'div',
        { style: { border: '1px solid var(--border, #e5e7eb)', borderRadius: '8px', padding: '8px 12px' } },
        el('div', { style: { fontSize: '11.5px', color: 'var(--muted-foreground, #6b7280)' } }, 'Status'),
        el('div', { style: { fontSize: '13.5px', fontWeight: 600, marginTop: '2px' } }, !info ? 'Checking…' : healthy ? 'Connected' : 'Unavailable'),
      ),
      el(
        'div',
        { style: { border: '1px solid var(--border, #e5e7eb)', borderRadius: '8px', padding: '8px 12px' } },
        el('div', { style: { fontSize: '11.5px', color: 'var(--muted-foreground, #6b7280)' } }, 'Version'),
        el(
          'div',
          { style: { fontSize: '13.5px', fontWeight: 600, fontFamily: 'ui-monospace, monospace', marginTop: '2px' } },
          (info && info.status && ((info.status.service && info.status.service.version) || info.status.version)) || '—',
        ),
      ),
      el(
        'div',
        { style: { border: '1px solid var(--border, #e5e7eb)', borderRadius: '8px', padding: '8px 12px' } },
        el('div', { style: { fontSize: '11.5px', color: 'var(--muted-foreground, #6b7280)' } }, 'Indexed assets'),
        el('div', { style: { fontSize: '13.5px', fontWeight: 600, marginTop: '2px' } }, info && info.total !== null ? String(info.total) : '—'),
      ),
    ),
  )
}
