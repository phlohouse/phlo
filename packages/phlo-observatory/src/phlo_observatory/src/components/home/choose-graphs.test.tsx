// @vitest-environment jsdom
/** Checks choosing the graphs on Home: what is added, moved, changed, taken off and saved. */
import {
  cleanup,
  createEvent,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { newGraph } from '@/lib/home-graphs'
import { graphView } from '@/lib/home-graphs.fixture'
import { forgetReads } from '@/lib/use-read'
import { ChooseGraphs } from './choose-graphs'
import type { HomeGraph } from '@/lib/data/api/home-graphs'

const { navigate, api, getSemanticCatalog } = vi.hoisted(() => ({
  navigate: vi.fn(),
  api: {
    getHomeGraphs: vi.fn(),
    tryHomeGraph: vi.fn(),
    saveHomeGraphs: vi.fn(),
  },
  getSemanticCatalog: vi.fn(),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useNavigate: () => navigate,
  useBlocker: () => undefined,
  useRouter: () => ({ invalidate: vi.fn() }),
  useRouterState: () => 1,
}))
vi.mock('@/lib/data/api/home-graphs', () => api)
vi.mock('@/lib/data/api/semantic', () => ({ getSemanticCatalog }))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: true }),
}))

const now = (chosen = false) => ({
  found: {
    chosen,
    revision: 'r1',
    total: 2,
    today: '2026-12-25',
    counted_at: '2026-12-25T06:00:00Z',
    graphs: [
      graphView('revenue', {}, { label: 'Revenue' }),
      graphView('orders', {}, { label: 'Orders' }),
      graphView(
        'revenue',
        { by: 'customers__city' },
        {
          label: 'Revenue',
          by_label: 'City',
          parts: [
            { name: 'Leeds', value: 30 },
            { name: 'York', value: 20 },
          ],
        },
      ),
    ],
  },
})
const dimension = (name: string, type: string) => ({
  name,
  type,
  model: 'orders',
  label: null,
  description: null,
  time_granularity: null,
})

beforeEach(() => {
  forgetReads()
  vi.clearAllMocks()
  api.getHomeGraphs.mockResolvedValue(now())
  api.tryHomeGraph.mockImplementation(
    ({ data: { graph } }: { data: { graph: HomeGraph } }) =>
      Promise.resolve(graphView(graph.metric, graph)),
  )
  api.saveHomeGraphs.mockResolvedValue({ state: 'live' })
  getSemanticCatalog.mockResolvedValue({
    dimensions: [
      dimension('orders__day', 'time'),
      dimension('customers__city', 'categorical'),
    ],
    metrics: ['revenue', 'orders'].map((name) => ({
      name,
      label: name === 'revenue' ? 'Revenue' : 'Orders',
      dimensions: ['orders__day', 'customers__city'],
    })),
  })
})
afterEach(cleanup)

const open = async () => {
  const shown = render(<ChooseGraphs env="prod" />)
  await screen.findByRole('list', { name: 'Orders' })
  return shown
}
const press = (name: string | RegExp) =>
  userEvent.click(screen.getByRole('button', { name }))
const onHome = () =>
  within(screen.getByRole('region', { name: 'On Home' }))
    .getAllByRole('button', { name: /^Take .* off Home$/ })
    .map((one) => one.getAttribute('aria-label')?.slice(5, -9))
const saved = () => api.saveHomeGraphs.mock.calls[0][0].data
const revenue = newGraph('revenue', null)
const orders = newGraph('orders', null)
const cities = newGraph('revenue', 'customers__city')

/** Drags one thing over another, on its left or right half, and lets go. */
async function drag(from: Element, to: Element, side: 'left' | 'right') {
  const dataTransfer = { setData: vi.fn(), effectAllowed: '' }
  fireEvent.dragStart(from, { dataTransfer })
  // The page takes it up a moment later, and then shows where it can go.
  await screen.findByText('Drop it here to put it last')
  to.getBoundingClientRect = () => new DOMRect(0, 0, 100, 50)
  const over = createEvent.dragOver(to, { dataTransfer })
  Object.defineProperty(over, 'clientX', { value: side === 'left' ? 10 : 90 })
  fireEvent(to, over)
  fireEvent.drop(to, { dataTransfer })
}
const tile = (name: string) => {
  const found = screen
    .getByRole('button', { name: `Take ${name} off Home` })
    .closest('[draggable]')
  if (!found) throw new Error(`${name} cannot be dragged`)
  return found
}

describe('choosing the graphs on Home', () => {
  it('starts with what Home shows now, and has nothing to save yet', async () => {
    const { container } = await open()
    expect(onHome()).toEqual(['Revenue', 'Orders', 'Revenue by city, 7 days'])
    expect(
      screen.getByRole<HTMLButtonElement>('button', { name: 'Save' }).disabled,
    ).toBe(true)
    expect(screen.queryByRole('button', { name: 'Let phlo pick' })).toBeNull()
    expect((await axe(container)).violations).toEqual([])
  })

  it('adds a graph, takes another off, and saves both for everyone', async () => {
    await open()
    await press('Add Orders, by city')
    await press('Take Orders off Home')
    await press('Save')
    expect(saved()).toEqual({
      env: 'prod',
      revision: 'r1',
      graphs: [revenue, cities, newGraph('orders', 'customers__city')],
    })
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith({
        to: '/',
        search: { env: 'prod', pick: 'day' },
      }),
    )
  })

  it('puts a graph before the one it is dropped on', async () => {
    await open()
    await drag(tile('Orders'), tile('Revenue'), 'left')
    expect(onHome()).toEqual(['Orders', 'Revenue', 'Revenue by city, 7 days'])
  })

  it('takes a graph from the list to where it is dropped', async () => {
    await open()
    const [, way] = within(
      screen.getByRole('list', { name: 'Orders' }),
    ).getAllByRole('listitem')
    await drag(way, tile('Revenue by city, 7 days'), 'left')
    await press('Save')
    expect(saved().graphs).toEqual([
      revenue,
      orders,
      newGraph('orders', 'customers__city'),
      cities,
    ])
  })

  it('changes the title and the place of the picked graph', async () => {
    const { container } = await open()
    await press('Revenue by city, 7 days')
    await userEvent.click(
      screen.getByRole('checkbox', { name: 'As a percentage of the whole' }),
    )
    await userEvent.type(
      screen.getByRole('textbox', { name: 'Title' }),
      'Where it sells{Enter}',
    )
    expect((await axe(container)).violations).toEqual([])
    // The title is no reason to count again.
    expect(api.tryHomeGraph).toHaveBeenCalledTimes(1)
    await press('Orders')
    await press('Earlier')
    await press('Save')
    expect(saved().graphs).toEqual([
      orders,
      revenue,
      { ...cities, share: true, title: 'Where it sells' },
    ])
  })

  it('leaves the choice to phlo again', async () => {
    api.getHomeGraphs.mockResolvedValue(now(true))
    await open()
    await press('Let phlo pick')
    expect(saved().graphs).toBeNull()
  })

  it('stays open and says why, when it could not be saved', async () => {
    api.saveHomeGraphs.mockRejectedValue(
      new Error('Someone else changed the graphs on Home.'),
    )
    await open()
    await press('Take Orders off Home')
    await press('Save')
    expect(
      await screen.findByText('Someone else changed the graphs on Home.'),
    ).toBeTruthy()
    expect(navigate).not.toHaveBeenCalled()
  })
})
