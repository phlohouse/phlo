/** What agents asked for. Approving one does its steps, up to one that ends something. */
const minutesAgo = (minutes) =>
  new Date(Date.now() - minutes * 60_000).toISOString()
const open = ['pending', 'running', 'paused']

const step = (action, title, more = {}) => ({
  number: 1,
  action,
  title,
  target: null,
  area: 'Runs',
  arguments: {},
  ends: false,
  sign_with: null,
  secrets: [],
  changes: [],
  foretold: null,
  state: 'waiting',
  said: null,
  result: null,
  ...more,
})

const request = (id, title, minutes, steps, more = {}) => ({
  id: String(id).padStart(32, '0'),
  title,
  why: 'The load of last night missed two days.',
  asked_name: 'ada@example.com',
  through: 'mcp',
  asked_at: minutesAgo(minutes),
  state: 'pending',
  by_itself: false,
  ahead: false,
  interrupted: false,
  decided_name: null,
  decided_at: null,
  finished_at: null,
  reason: null,
  undoes: null,
  undone_by: null,
  way_back: null,
  shown_once: {},
  steps: steps.map((one, index) => ({ ...one, number: index + 1 })),
  ...more,
})

const model = (vat) =>
  [
    'select',
    '  order_day,',
    `  sum(amount${vat}) as revenue`,
    'from silver.orders',
    'group by order_day',
    '',
  ].join('\n')

const asked = () => [
  request(
    1,
    'Load the missing days and tidy up',
    4,
    [
      step('asset_run', 'Load a table', {
        target: 'bronze/orders',
        area: 'Tables',
        arguments: { env: 'staging', partitions: ['2026-10-08', '2026-10-09'] },
        foretold: { runs: 2 },
      }),
      step('change_create', 'Change models', {
        target: 'gold.revenue_by_day',
        area: 'Models',
        arguments: { env: 'staging', model: 'gold.revenue_by_day' },
        changes: [
          {
            label: 'gold.revenue_by_day',
            before: model(''),
            after: model(' - vat'),
          },
        ],
      }),
      step('branch_delete', 'Delete a branch', {
        target: 'fix-orders',
        area: 'Branches',
        arguments: { env: 'staging', branch_name: 'fix-orders' },
        ends: true,
      }),
    ],
    { why: 'Orders of 8 and 9 October are missing, and revenue counts VAT.' },
  ),
  request(2, 'Merge a branch', 12, [
    step('branch_merge', 'Merge a branch', {
      target: 'candidate into main',
      area: 'Branches',
      arguments: { env: 'staging', branch_name: 'candidate', target: 'main' },
      sign_with: 'The checks of candidate passed.',
      ends: true,
    }),
  ]),
  request(3, 'Set a password', 20, [
    step('secrets.set', 'Set a password', {
      target: 'SHOP_API_KEY',
      area: 'Access',
      arguments: { name: 'SHOP_API_KEY' },
      secrets: [
        {
          name: 'value',
          label: 'Password or key',
          kind: 'password',
          required: true,
          default: '',
          placeholder: '',
          help: 'phlo keeps it with the project’s secrets, under the name above.',
          help_url: null,
        },
      ],
    }),
  ]),
  request(
    4,
    'Describe a table',
    90,
    [
      step('descriptions_save', 'Describe a table', {
        target: 'silver/orders',
        area: 'Catalog',
        arguments: { env: 'staging', asset_id: 'silver/orders' },
        changes: [
          {
            label: 'silver/orders',
            before: 'Orders.',
            after: 'One row for each order of the shop, without test orders.',
          },
          { label: 'order_id', before: null, after: 'The number on the bill.' },
        ],
        state: 'done',
        result: { asset_id: 'silver/orders', saved: 2 },
      }),
    ],
    {
      state: 'done',
      decided_name: 'grace',
      decided_at: minutesAgo(80),
      finished_at: minutesAgo(80),
      way_back: ['Undo a change'],
    },
  ),
  request(
    5,
    'Stop services',
    300,
    [
      step('services.stop', 'Stop services', {
        target: 'reports',
        area: 'Services',
        arguments: { services: ['reports'] },
        ends: true,
        state: 'failed',
        said: 'warehouse still needs reports.',
      }),
    ],
    {
      state: 'failed',
      decided_name: 'grace',
      decided_at: minutesAgo(290),
      finished_at: minutesAgo(290),
    },
  ),
  request(
    6,
    'Rerun the export',
    1500,
    [step('run_retry', 'Run something again', { state: 'skipped' })],
    {
      state: 'rejected',
      decided_name: 'grace',
      decided_at: minutesAgo(1400),
      finished_at: minutesAgo(1400),
      reason: 'The export is replaced next week.',
    },
  ),
]

const action = (name, title, does, area, more = {}) => ({
  name,
  title,
  does,
  area,
  level: 'ask',
  may_be_auto: true,
  ends: false,
  ...more,
})

const actions = [
  action(
    'asset_run',
    'Load a table',
    'Loads a table, or some days of it.',
    'Tables',
    { level: 'auto' },
  ),
  action(
    'table_rollback',
    'Go back to an earlier version of a table',
    'Makes an earlier version of a table the one that people read.',
    'Tables',
    { may_be_auto: false, ends: true },
  ),
  action(
    'branch_create',
    'Make a branch',
    'Makes a branch of the tables to try something on.',
    'Branches',
  ),
  action(
    'branch_merge',
    'Merge a branch',
    'Publishes what is on a branch.',
    'Branches',
    { may_be_auto: false, ends: true },
  ),
  action(
    'services.restart',
    'Restart services',
    'Stops services and starts them again.',
    'Services',
    { level: 'never', ends: true },
  ),
]

function decide(one, { decision, reason, run_all: runAll }) {
  one.decided_name = 'grace'
  one.decided_at = minutesAgo(0)
  one.reason = reason ?? null
  const waiting = one.steps.filter(({ state }) => state === 'waiting')
  if (decision === 'reject') {
    waiting.forEach((each) => Object.assign(each, { state: 'skipped' }))
    one.state = one.state === 'paused' ? 'stopped' : 'rejected'
    return
  }
  const stop = waiting.findIndex(({ ends }, at) => at > 0 && ends && !runAll)
  waiting
    .slice(0, stop < 0 ? undefined : stop)
    .forEach((each) => Object.assign(each, { state: 'done' }))
  one.state = stop < 0 ? 'done' : 'paused'
  if (one.state === 'done') one.finished_at = minutesAgo(0)
}

export function requestAnswers() {
  const requests = asked()
  const waiting = () =>
    requests.filter(({ state }) => open.includes(state)).length
  return (method, url, body, startJob) => {
    const about = url.pathname.replace('/api/v1', '')
    if (about === '/actions')
      return {
        items: actions,
        total: actions.length,
        areas: ['Branches', 'Services', 'Tables'],
        commands: [],
      }
    if (about === '/agents/levels' && method === 'PUT') {
      const { levels } = JSON.parse(body)
      actions.forEach((one) => {
        one.level = levels[one.name] ?? one.level
      })
      return startJob()
    }
    if (about === '/action-requests')
      return {
        items: requests.map((one) => ({
          ...one,
          said: one.steps.find(({ state }) => state === 'failed')?.said ?? null,
        })),
        waiting: waiting(),
      }
    const [, id, what] =
      /^\/action-requests\/([0-9a-f]{32})(?:\/(decide|undo))?$/.exec(about) ??
      []
    const one = requests.find((known) => known.id === id)
    if (what === 'decide') decide(one, JSON.parse(body))
    if (what !== 'undo') return one
    const back = request(
      requests.length + 1,
      `Undo: ${one.title}`,
      0,
      one.way_back.map((title) =>
        step('change_undo', title, { state: 'done' }),
      ),
      {
        state: 'done',
        why: 'grace took it back.',
        through: 'observatory',
        decided_name: 'grace',
        decided_at: minutesAgo(0),
        undoes: one.id,
      },
    )
    Object.assign(one, { undone_by: back.id, way_back: null })
    requests.unshift(back)
    return back
  }
}
