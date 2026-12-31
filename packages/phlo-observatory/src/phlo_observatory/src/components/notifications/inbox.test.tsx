// @vitest-environment jsdom
/** The list behind the bell: what it asks for, what it says and what it marks as read. */
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  getNotifications,
  markNotificationsRead,
} from '@/lib/data/api/notifications'
import { chooseDomains } from '@/lib/domains'
import { forgetReads } from '@/lib/use-read'
import { alertPlaces } from '@/lib/alert-places.fixture'
import { NotificationsButton } from './inbox'
import type {
  AlertItem,
  FailedLoadItem,
  NotificationItem,
} from '@/lib/data/api/notifications'

const navigate = vi.hoisted(() => vi.fn())
const host = vi.hoisted(() => ({
  getAlerts: vi.fn(),
  getHostJobs: vi.fn(),
  getAlertPlaces: vi.fn(),
}))
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original()),
  ...host,
}))
vi.mock('@tanstack/react-router', () => ({
  useRouterState: () => undefined,
  useRouter: () => ({ navigate, invalidate: vi.fn() }),
  linkOptions: (link: unknown) => link,
  Link: ({
    children,
    onClick,
  }: {
    children: React.ReactNode
    onClick: () => void
  }) => (
    <a
      href="/?pick=problem:problem-1"
      onClick={(event) => {
        event.preventDefault()
        onClick()
      }}
    >
      {children}
    </a>
  ),
}))
vi.mock('@/lib/data/api/notifications', () => ({
  getNotifications: vi.fn(),
  markNotificationsRead: vi.fn(),
}))
vi.mock('@/components/ui/dialog', () => ({
  Dialog: ({
    open,
    onOpenChange,
    children,
  }: {
    open: boolean
    onOpenChange: (value: boolean) => void
    children: React.ReactNode
  }) =>
    open ? (
      <div role="dialog">
        <button onClick={() => onOpenChange(false)}>Close</button>
        {children}
      </div>
    ) : null,
  DialogContent: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  DialogHeader: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  DialogBody: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  DialogFooter: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  DialogTitle: ({ children }: { children: React.ReactNode }) => (
    <h2>{children}</h2>
  ),
}))
afterEach(cleanup)
beforeEach(() => {
  vi.resetAllMocks()
  forgetReads()
  window.localStorage.clear()
  host.getAlerts.mockResolvedValue(null)
  vi.mocked(getNotifications).mockImplementation(({ data }) =>
    Promise.resolve({
      env: data.env,
      view: data.view ?? 'for_you',
      unread: 1,
      truncated: false,
      observed_at: '2026-10-22T13:00:00Z',
      loads_known: true,
      items: [
        {
          id: 'event-1',
          type: 'problem',
          problem_id: 'problem-1',
          title: 'Audit failed on actual results',
          asset_id: 'silver/qc_results',
          domain: 'QC',
          actor: '3f1c-sensor',
          actor_name: 'actual-sensor',
          kind: 'solved',
          occurred_at: '2026-10-22T12:00:00Z',
          read: false,
        },
      ],
    }),
  )
  vi.mocked(markNotificationsRead).mockResolvedValue({ event_ids: ['event-1'] })
})

describe('notification inbox', () => {
  it('pages older activity and resets continuation when filtering unread events', async () => {
    vi.mocked(getNotifications).mockImplementation(({ data }) =>
      Promise.resolve({
        env: data.env,
        view: data.view ?? 'for_you',
        unread: 1,
        truncated: !data.after,
        observed_at: '2026-10-22T13:00:00Z',
        loads_known: true,
        next_cursor: data.after ? null : 'opaque+/cursor=',
        items: [
          {
            id: data.after ? 'event-2' : 'event-1',
            type: 'problem',
            problem_id: 'problem-1',
            title: data.after ? 'Older note' : 'Newest note',
            asset_id: 'silver/qc_results',
            domain: 'QC',
            actor: '3f1c-sensor',
            actor_name: 'actual-sensor',
            kind: 'noted',
            occurred_at: '2026-10-22T12:00:00Z',
            read: false,
          },
        ],
      }),
    )
    render(<NotificationsButton env="sandbox" />)
    fireEvent.click(screen.getByRole('button', { name: /^Notifications/ }))
    await screen.findByText(/Newest note/)
    fireEvent.click(screen.getByRole('button', { name: 'Older activity' }))
    await screen.findByText(/Older note/)
    expect(getNotifications).toHaveBeenLastCalledWith({
      data: { env: 'sandbox', view: 'for_you', after: 'opaque+/cursor=' },
    })
    fireEvent.click(screen.getByRole('checkbox', { name: 'Unread only' }))
    await screen.findByText(/Newest note/)
    expect(getNotifications).toHaveBeenLastCalledWith({
      data: { env: 'sandbox', view: 'for_you', unread_only: true },
    })
    expect(
      screen.getByRole<HTMLButtonElement>('button', { name: 'Newer activity' })
        .disabled,
    ).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Mark all read' }))
    await screen.findByText('0 unread in this list')
    expect(screen.queryByText(/Newest note/)).toBeNull()
    expect(
      screen.getByRole<HTMLButtonElement>('button', { name: 'Older activity' })
        .disabled,
    ).toBe(false)
  })
  it('looks for unread ones, switches scoped filters and marks the listed event', async () => {
    render(<NotificationsButton env="sandbox" />)
    await screen.findByRole('button', { name: 'Notifications, some unread' })
    expect(getNotifications).toHaveBeenCalledExactlyOnceWith({
      data: { env: 'sandbox', limit: 1, unread_only: true },
    })
    fireEvent.click(screen.getByRole('button', { name: /^Notifications/ }))
    await waitFor(() =>
      expect(screen.getByText('actual-sensor solved a problem')).toBeTruthy(),
    )
    expect(getNotifications).toHaveBeenCalledWith({
      data: { env: 'sandbox', view: 'for_you' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Watching' }))
    await waitFor(() =>
      expect(getNotifications).toHaveBeenLastCalledWith({
        data: { env: 'sandbox', view: 'watching' },
      }),
    )
    await waitFor(() =>
      expect(
        screen
          .getByRole('button', { name: 'Mark all read' })
          .hasAttribute('disabled'),
      ).toBe(false),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Mark all read' }))
    await waitFor(() =>
      expect(markNotificationsRead).toHaveBeenCalledWith({
        data: { env: 'sandbox', eventIds: ['event-1'] },
      }),
    )
    await waitFor(() =>
      expect(screen.getByText('0 unread in this list')).toBeTruthy(),
    )
    fireEvent.click(screen.getByRole('link', { name: 'See the problem' }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })
  it('says what would show here when there is nothing, with no dot on the bell', async () => {
    vi.mocked(getNotifications).mockResolvedValue({
      env: 'sandbox',
      view: 'for_you',
      items: [],
      unread: 0,
      truncated: false,
      observed_at: '2026-10-22T13:00:00Z',
      loads_known: true,
    })
    render(<NotificationsButton env="sandbox" />)
    fireEvent.click(screen.getByRole('button', { name: /^Notifications/ }))
    await waitFor(() =>
      expect(screen.getByText('No notifications for you')).toBeTruthy(),
    )
    expect(screen.getByText(/a problem that you are on/)).toBeTruthy()
    expect(
      screen.queryByRole('button', { name: 'Notifications, some unread' }),
    ).toBeNull()
    expect(markNotificationsRead).not.toHaveBeenCalled()
  })
  it('does not show successful read state when persistence fails', async () => {
    vi.mocked(markNotificationsRead).mockRejectedValue(
      new Error('Read receipt unavailable'),
    )
    render(<NotificationsButton env="sandbox" />)
    fireEvent.click(screen.getByRole('button', { name: /^Notifications/ }))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Mark read' })).toBeTruthy(),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Mark read' }))
    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toContain(
        'Read receipt unavailable',
      ),
    )
    expect(screen.getByText('1 unread in this list')).toBeTruthy()
  })
  const failing = (
    more: Partial<FailedLoadItem['reason']> = {},
    read = false,
  ): FailedLoadItem => ({
    type: 'failed_load',
    id: 'load:0123456789ab:1',
    occurred_at: '2026-10-22T12:00:00Z',
    read,
    reason: {
      id: '0123456789ab',
      kind: 'unreachable',
      title: 'shop-db did not answer',
      detail: 'Connection refused',
      subject: 'shop-db',
      error_type: 'ConnectionError',
      file: null,
      line: null,
      stage: null,
      first_failed_at: '2026-10-22T12:00:00Z',
      last_failed_at: '2026-10-22T12:30:00Z',
      latest_run_id: 'run-2',
      run_count: 2,
      stopped_count: 1,
      recovered_count: 0,
      replaced_count: 0,
      gone_count: 0,
      retrying_count: 0,
      never_loaded_count: 0,
      buckets: [],
      domains: [{ domain: 'Shop', count: 1, files: 0, names: ['orders'] }],
      affected: ['orders'],
      missing: [],
      missing_count: 0,
      jobs: [],
      ...more,
    },
  })
  const holding = (items: Array<NotificationItem>, known = true) =>
    vi.mocked(getNotifications).mockResolvedValue({
      env: 'sandbox',
      view: 'for_you',
      observed_at: '2026-10-22T13:00:00Z',
      items,
      loads_known: known,
      unread: items.filter((item) => !item.read).length,
      truncated: false,
    })

  it('says why loads fail and what they hold up, and marks that as read', async () => {
    holding([failing()])
    vi.mocked(markNotificationsRead).mockResolvedValue({
      event_ids: ['load:0123456789ab:1'],
    })
    render(<NotificationsButton env="sandbox" />)
    fireEvent.click(screen.getByRole('button', { name: /^Notifications/ }))
    await screen.findByText(/shop-db did not answer/)
    expect(screen.getByText('Loads fail')).toBeTruthy()
    expect(
      screen.getByText(/orders could not be loaded without it/),
    ).toBeTruthy()
    expect(
      screen.getByText(/2 runs failed for this in 7 days, the last one at/),
    ).toBeTruthy()
    expect(screen.getByRole('link', { name: 'See what to check' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Mark read' }))
    await screen.findByText('0 unread in this list')
    expect(markNotificationsRead).toHaveBeenCalledWith({
      data: { env: 'sandbox', eventIds: ['load:0123456789ab:1'] },
    })
    // The bell looks again once the list is closed.
    holding([])
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    await waitFor(() =>
      expect(
        screen.getByRole('button', { name: 'Notifications' }),
      ).toBeTruthy(),
    )
  })

  it('says that a load works again', async () => {
    holding([failing({ stopped_count: 0, recovered_count: 1 }, true)])
    render(<NotificationsButton env="sandbox" />)
    fireEvent.click(screen.getByRole('button', { name: /^Notifications/ }))
    await screen.findByText('Everything it stopped has worked since.')
    expect(screen.getByText('Loads failed')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Mark read' })).toBeNull()
  })

  it('does not call a list empty when the runs could not be read', async () => {
    holding([], false)
    render(<NotificationsButton env="sandbox" />)
    fireEvent.click(screen.getByRole('button', { name: /^Notifications/ }))
    await screen.findByText(/could not read the runs/)
    expect(screen.queryByText('No notifications for you')).toBeNull()
  })

  it('asks about the domains that someone chose on Home', async () => {
    chooseDomains('sandbox', ['Shop'])
    render(<NotificationsButton env="sandbox" />)
    await waitFor(() =>
      expect(getNotifications).toHaveBeenCalledWith({
        data: {
          env: 'sandbox',
          limit: 1,
          unread_only: true,
          domains: ['Shop'],
        },
      }),
    )
  })

  const alert = (more: Partial<AlertItem> = {}): AlertItem => ({
    type: 'alert',
    id: 'alert:aaaaaaaaaaaa:1',
    kind: 'service_unhealthy',
    title: 'Service unhealthy: trino',
    message: 'trino is unhealthy: it keeps restarting.',
    severity: 'critical',
    asset_id: null,
    domain: null,
    run_id: null,
    occurred_at: '2026-10-22T12:00:00Z',
    times: 1,
    over_at: null,
    read: false,
    ...more,
  })

  it('shows alerts with where to look, and says when one is over', async () => {
    holding([
      alert({ times: 3 }),
      alert({
        id: 'alert:bbbbbbbbbbbb:1',
        kind: 'computer_low',
        title: 'Little memory is left',
        over_at: '2026-10-22T12:20:00Z',
        read: true,
      }),
    ])
    render(<NotificationsButton env="sandbox" />)
    fireEvent.click(screen.getByRole('button', { name: /^Notifications/ }))
    await screen.findByText('Service unhealthy: trino')
    expect(screen.getByText(/keeps restarting/)).toBeTruthy()
    expect(screen.getByText(/3 times in 7 days, the last one/)).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Open Services' })).toBeTruthy()
    expect(screen.getByText(/All is well again since/)).toBeTruthy()
  })

  it('offers an admin to show what is missing here', async () => {
    host.getAlerts.mockResolvedValue({
      on: true,
      to: null,
      by_hand: false,
      away: true,
      observatory: false,
    })
    host.getHostJobs.mockResolvedValue({ helper: { running: true }, items: [] })
    host.getAlertPlaces.mockResolvedValue({ result: { places: alertPlaces } })
    render(<NotificationsButton env="sandbox" />)
    fireEvent.click(screen.getByRole('button', { name: /^Notifications/ }))
    fireEvent.click(
      await screen.findByRole('button', { name: 'Show them here' }),
    )
    const go = await screen.findByRole('button', { name: 'Turn it on' })
    expect(go).toHaveProperty('disabled', false)
  })

  describe('with notifications of the browser', () => {
    const shown: Array<{ title: string; body?: string; open: () => void }> = []
    class FakeNotification {
      static permission: NotificationPermission = 'default'
      static requestPermission = () => {
        FakeNotification.permission = 'granted'
        return Promise.resolve('granted' as const)
      }
      onclick: () => void = () => {}
      close = () => {}
      constructor(title: string, options?: NotificationOptions) {
        shown.push({
          title,
          body: options?.body,
          open: () => this.onclick(),
        })
      }
    }
    beforeEach(() => {
      shown.length = 0
      FakeNotification.permission = 'default'
      vi.stubGlobal('Notification', FakeNotification)
      vi.stubGlobal('isSecureContext', true)
      vi.spyOn(window, 'focus').mockImplementation(() => {})
    })
    afterEach(() => {
      vi.useRealTimers()
      vi.unstubAllGlobals()
    })
    const turnOn = async () => {
      fireEvent.click(screen.getByRole('button', { name: /^Notifications/ }))
      fireEvent.click(
        await screen.findByRole('checkbox', { name: /of this browser/ }),
      )
      await waitFor(() =>
        expect(
          screen
            .getByRole('checkbox', { name: /of this browser/ })
            .getAttribute('aria-checked'),
        ).toBe('true'),
      )
    }

    it('tells what comes in from then on, once, and leads to it', async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true })
      holding([failing()])
      render(<NotificationsButton env="sandbox" tells />)
      await turnOn()
      await vi.advanceTimersByTimeAsync(1000)
      expect(shown).toEqual([])
      // The same load that fails once more is not news.
      holding([{ ...failing(), id: 'load:0123456789ab:2' }, alert()])
      await vi.advanceTimersByTimeAsync(121_000)
      // On a busy machine the answer comes a moment after the clock.
      await waitFor(() =>
        expect(shown.map(({ title }) => title)).toEqual([
          'Service unhealthy: trino',
        ]),
      )
      shown[0].open()
      expect(navigate).toHaveBeenCalledWith(
        expect.objectContaining({ to: '/services' }),
      )
    })

    it('puts many at once in one', async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true })
      holding([])
      render(<NotificationsButton env="sandbox" tells />)
      await turnOn()
      await vi.advanceTimersByTimeAsync(1000)
      holding(['a', 'b', 'c', 'd'].map((id) => alert({ id: `alert:${id}:1` })))
      await vi.advanceTimersByTimeAsync(61_000)
      expect(shown.map(({ title }) => title)).toEqual([
        '4 new notifications from phlo',
      ])
    })

    it('says so when the browser refuses', async () => {
      FakeNotification.permission = 'denied'
      render(<NotificationsButton env="sandbox" tells />)
      fireEvent.click(screen.getByRole('button', { name: /^Notifications/ }))
      expect(
        await screen.findByText(/Your browser blocks notifications/),
      ).toBeTruthy()
    })
  })
})
