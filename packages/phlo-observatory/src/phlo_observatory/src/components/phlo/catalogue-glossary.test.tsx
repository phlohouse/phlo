/** @vitest-environment jsdom */
/** People add a glossary term on the Catalogue page, give it to a table, and take both away. */
import { readFileSync } from 'node:fs'
import * as React from 'react'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

// The page comes from another package, and Observatory loads its text while it runs.
const PAGE = `data:text/javascript,${encodeURIComponent(
  readFileSync(
    '../../../phlo-catalog-plugin/src/phlo_catalog_plugin/observatory_assets/catalog.js',
    'utf8',
  ),
)}`
const API = '/api/v1/catalog'

type Term = {
  id: string
  name: string
  definition: string
  synonyms: Array<string>
  parent_id: string | null
}
type Sent = { method: string; path: string; body: unknown }

/** The catalogue as far as the page asks: one table, and the terms that people add. */
function catalogue(sent: Array<Sent>, refuse: () => boolean) {
  let terms: Array<Term> = []
  let given: Array<string> = []
  const table = () => ({
    id: 'sales',
    urn: 'phlo:shop:gold.sales',
    kind: 'model',
    name: 'sales',
    owners: [],
    tags: [],
    columns: [],
    signals: [],
    terms: terms.filter((term) => given.includes(term.name)),
  })
  const branch = (parent: string | null): Array<unknown> =>
    terms
      .filter((term) => term.parent_id === parent)
      .map((term) => ({
        term,
        asset_count: given.includes(term.name) ? 1 : 0,
        children: branch(term.id),
      }))
  const change = ({ method, path, body }: Sent) => {
    if (method === 'DELETE') {
      terms = terms.filter((term) => path !== `${API}/terms/${term.id}`)
      return null
    }
    if (method === 'PATCH') {
      given = (body as { term_names: Array<string> }).term_names
      return table()
    }
    const term = { synonyms: [], ...(body as Omit<Term, 'id' | 'synonyms'>) }
    terms = [...terms, { id: `id-${term.name}`, ...term }]
    return terms.at(-1)
  }
  const read = (path: string) => {
    const answers: Array<[string, () => unknown]> = [
      ['/status', () => ({ enabled: true, status: 'ok' })],
      ['/terms/tree', () => branch(null)],
      ['/terms/', () => []],
      ['/changes', () => []],
      ['/assets/sales/lineage', () => ({ nodes: [], edges: [] })],
      ['/assets/sales', table],
      ['/assets?', () => ({ items: [table()], total: 1, facets: {} })],
    ]
    const found = answers.find(([start]) => path.startsWith(API + start))
    if (!found) throw new Error(`The page asked for ${path}`)
    return found[1]()
  }
  return (path: string, init?: { method?: string; body?: string }) => {
    const method = init?.method ?? 'GET'
    if (method === 'GET') return Promise.resolve(read(path))
    const body: unknown = init?.body ? JSON.parse(init.body) : undefined
    sent.push({ method, path, body })
    return refuse()
      ? Promise.reject(new Error('HTTP 403'))
      : Promise.resolve(change({ method, path, body }))
  }
}

const sent: Array<Sent> = []
let refused = false

beforeEach(async () => {
  sent.length = 0
  refused = false
  vi.stubGlobal('__phloReact', React)
  vi.stubGlobal(
    '__phloApiFetch',
    catalogue(sent, () => refused),
  )
  const { CatalogExtensionPage } = await import(/* @vite-ignore */ PAGE)
  render(React.createElement(CatalogExtensionPage))
  fireEvent.click(await screen.findByRole('tab', { name: 'Glossary (0)' }))
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function add(name: string, meaning: string) {
  fireEvent.change(screen.getByLabelText('Term'), { target: { value: name } })
  fireEvent.change(screen.getByLabelText('What it means'), {
    target: { value: meaning },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Add term' }))
}

it('adds a term, and another that belongs under it', async () => {
  add(' Order ', 'One purchase.')
  await screen.findByRole('tab', { name: 'Glossary (1)' })
  expect(sent).toEqual([
    {
      method: 'POST',
      path: `${API}/terms`,
      body: { name: 'Order', definition: 'One purchase.', parent_id: null },
    },
  ])

  fireEvent.change(screen.getByLabelText('Belongs under'), {
    target: { value: 'id-Order' },
  })
  add('Returned order', '')
  await screen.findByRole('tab', { name: 'Glossary (2)' })
  expect(sent[1].body).toMatchObject({ parent_id: 'id-Order' })
})

it('gives a term to a table and takes it away, then removes the term', async () => {
  add('Revenue', 'What customers paid.')
  await screen.findByRole('tab', { name: 'Glossary (1)' })

  fireEvent.click(screen.getByRole('tab', { name: 'Assets (1)' }))
  fireEvent.change(screen.getByLabelText('Add a glossary term'), {
    target: { value: 'Revenue' },
  })
  const take = await screen.findByRole('button', {
    name: 'Remove term Revenue',
  })
  expect(sent[1]).toEqual({
    method: 'PATCH',
    path: `${API}/assets/sales`,
    body: { term_names: ['Revenue'] },
  })
  fireEvent.click(take)
  await screen.findByText('No terms')
  expect(sent[2].body).toEqual({ term_names: [] })

  fireEvent.click(screen.getByRole('tab', { name: 'Glossary (1)' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Remove term' }))
  await screen.findByRole('tab', { name: 'Glossary (0)' })
  expect(sent[3]).toMatchObject({
    method: 'DELETE',
    path: `${API}/terms/id-Revenue`,
  })
})

it('says when a term is there already, and when it was refused', async () => {
  add('Revenue', '')
  await screen.findByRole('tab', { name: 'Glossary (1)' })
  add('revenue', '')
  expect((await screen.findByRole('alert')).textContent).toContain('already')
  expect(sent).toHaveLength(1)

  refused = true
  add('Order', '')
  expect(
    (await screen.findByText(/Unable to add the term/)).textContent,
  ).toContain('permission')
  expect(screen.getByRole('tab', { name: 'Glossary (1)' })).toBeTruthy()
})
