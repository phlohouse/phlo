/** The lakehouse's computer: what it sees, and the few jobs it does when a page asks. */
const now = () => new Date().toISOString()
const token = 'a'.repeat(16)

const people = {
  puddle: 'One person on one machine',
  pond: 'A small team sharing one machine',
  lake: 'Many people and tools at once',
}

const plan = () => ({
  token,
  created_at: now(),
  from: '0.20.0',
  to: '0.21.0',
  packages: ['phlo', 'phlo-api', 'phlo-observatory'].map((name) => ({
    name,
    before: '0.20.0',
    after: '0.21.0',
  })),
  images: [
    { name: 'postgres', before: 'postgres:18.4', after: 'postgres:19.0' },
  ],
  reloaded: [{ name: 'postgres', from: 18, to: 19 }],
  settings: [
    {
      path: 'phlo.yaml',
      before: 'name: shop\nservices: [superset]\n',
      after: 'name: shop\nservices:\n  superset: {enabled: true}\n',
    },
  ],
  files: [{ path: '.phlo/docker-compose.yml', state: 'update' }],
  records: ['api.schema'],
  services: ['postgres', 'warehouse'],
  blockers: [],
  not_answering: ['warehouse'],
  whats_new: {
    problem: null,
    from_at: '2026-12-11T12:00:00Z',
    to_at: now(),
    link: 'https://github.com/phlohouse/phlo/compare/v0.20.0...v0.21.0',
    sections: [
      {
        name: 'Added',
        count: 1,
        notes: [
          {
            about: [],
            text: 'Try a model change on a private copy with `phlo try`',
          },
        ],
      },
    ],
    left_out: 2,
  },
})

const upgraded = () => ({
  token,
  from: '0.20.0',
  to: '0.21.0',
  created_at: now(),
  state: 'applied',
  backup_id: 'before-the-upgrade',
  started_at: now(),
  finished_at: now(),
  error: null,
  not_started: [],
  tables_checked: 7,
  can_go_back: true,
})

const tool = (name, title, does, more = {}) => ({
  name,
  service: name,
  title,
  does,
  group: 'look',
  shows: null,
  first: null,
  first_command: null,
  keeps: null,
  added: false,
  running: false,
  failing: false,
  installed: true,
  in_container: false,
  no_use: null,
  works_on: [],
  support: 'supported_core',
  port: null,
  web_page: false,
  page: null,
  only_package: false,
  comes_along: false,
  guide: null,
  ...more,
})

const step = (name, state, seconds) => ({
  name,
  about: null,
  state,
  started_at: seconds === null ? null : now(),
  seconds,
  usual_seconds: null,
})
const progress = {
  services: [],
  fetched_bytes: null,
  fetching_bytes: null,
  all_known: true,
  usual_seconds: null,
  can_stop: false,
  stopping: false,
}
const goes = {
  state: 'running',
  finished_at: null,
  going: {
    ...progress,
    steps: [
      step('Stop the services', 'running', 1),
      step('Start the services', 'coming', null),
    ],
    share: 0.2,
  },
}
const end = (job) =>
  job.state === 'running' &&
  Object.assign(job, {
    state: 'done',
    finished_at: now(),
    going: {
      ...progress,
      steps: [
        step('Stop the services', 'worked', 1),
        step('Start the services', 'worked', 2),
      ],
      share: null,
    },
  })
const toldOf = ({ name, services, to }) =>
  JSON.parse(JSON.stringify({ name, services, to }))
const workItem = {
  what: 'host_job',
  asked_by: 'sam',
  mine: true,
  run: null,
  doing: null,
  tables_done: 0,
  rows: null,
  checks_passed: 0,
  checks_failed: 0,
  usual_seconds: null,
  stopping: false,
}

const change = (more) => ({
  starts: [],
  prepares: [],
  stops: [],
  restarts: [],
  packages: [],
  removes_packages: [],
  moves_packages: [],
  passwords: [],
  needs: [],
  taken_ports: [],
  no_containers: null,
  settings: [
    {
      path: 'config/services.yaml',
      before: 'services:\n  enabled: []\n',
      after: 'services:\n  enabled: [superset]\n',
    },
  ],
  complete: true,
  ...more,
})
const tableSize = (table, bytes, files, old) => ({
  table,
  bytes,
  files,
  old_bytes: old,
  old_files: old ? files : 0,
  freeable_bytes: old,
  notes_bytes: 2_000_000,
  small_files: files >= 10 && bytes / files < 16 * 1024 ** 2,
})

const disk = {
  total_bytes: 500_000_000_000,
  free_bytes: 31_000_000_000,
  mark: 'warn',
}
const inProject = {
  place: '.phlo/ducklake/data/',
  url: '/shop/.phlo/ducklake/data/',
  in_project: true,
}
const place = (id, kind, title, bytes, more = {}) => ({
  id,
  kind,
  title,
  bytes,
  parts: [{ name: `.phlo/${id}`, bytes }],
  unused_bytes: null,
  command: null,
  ...more,
})
const places = [
  place('backups', 'backups', 'Backups', 86_000_000_000),
  place('images', 'computer', 'Container images', 30_000_000_000, {
    parts: [],
    unused_bytes: 11_000_000_000,
    command: 'phlo storage clear computer:images',
  }),
  place('minio', 'service', 'minio', 21_000_000_000),
]

const running = {
  running: true,
  mark: 'ok',
  stopped: false,
  can_stop: true,
  since: '2026-10-19T09:00:00Z',
  memory_bytes: 2147483648,
  cpu_percent: 12.5,
}
const down = {
  running: false,
  mark: 'off',
  stopped: true,
  can_stop: false,
  since: null,
  memory_bytes: null,
  cpu_percent: null,
}
const onHost = (name, about, needs) => ({
  service: name,
  about,
  needs,
  carries_pages: false,
  close_to_limit: false,
  memory_limit_bytes: 4294967296,
  history: [],
  ...running,
})

const service = (name) => ({ name, description: `What ${name} does` })

export function hostAnswers() {
  const superset = tool('superset', 'Superset', 'Make charts from tables.', {
    shows: 'A website of its own.',
    first: 'Sign in as admin, then make a chart.',
    keeps: 'Your dashboards are kept.',
    port: 8088,
  })
  const tools = [
    superset,
    tool('kafka', 'Kafka', 'Take in events as they happen.', {
      group: 'bring_in',
      support: 'preview',
      installed: false,
    }),
    tool('fivetran', 'Fivetran', 'Start the syncs of your Fivetran account.', {
      group: 'bring_in',
      only_package: true,
      installed: false,
      page: '/sources?tab=add',
      guide: 'https://phlohouse.com/docs/guides/sync-fivetran-connections',
    }),
  ]
  const backups = {
    not_possible: null,
    backups: [],
    schedule: { state: 'off', why_not: null },
    keep_days: null,
    keep_last: null,
    online: false,
    waits_for_runs: false,
    remote: null,
    free_bytes: 400_000_000_000,
  }
  const upgrades = {
    release: '0.20.0',
    not_possible: null,
    command: null,
    looked: null,
    plan: null,
    newer: null,
    upgrades: [],
  }
  const stack = (name, more) => ({
    name,
    who: people[name],
    tables: 'DuckLake',
    files: 'SeaweedFS',
    answers: 'DuckDB',
    branches: false,
    containers: true,
    containers_run: true,
    refuses: null,
    problems: [],
    to_look_at: [],
    has_old_tables: false,
    ...more,
  })
  const moves = {
    stack: 'pond',
    not_possible: null,
    stacks: [
      stack('puddle', { containers: false, containers_run: null }),
      stack('pond'),
      stack('lake', { tables: 'Iceberg', answers: 'Trino', branches: true }),
    ],
    moves: [],
  }
  const secret = (name, more) => ({
    name,
    description: `Password of ${name}`,
    made_by: 'phlo',
    used_by: ['postgres', 'phlo-api'],
    has_value: true,
    changed_at: '2026-01-01T00:00:00Z',
    swap: 'yes',
    why_not: null,
    waits_for: [],
    effects: [],
    changed_in: [],
    ...more,
  })
  const secrets = {
    kept: {
      form: 'plaintext',
      place: '.phlo/secrets/.env',
      readable: true,
      problem: null,
      key_file: '/home/sam/.config/sops/age/keys.txt',
      vaults: ['OpenBao'],
    },
    secrets: [secret('POSTGRES_PASSWORD', { changed_in: ['postgres'] })],
    blockers: [],
    unfinished: [],
  }
  const onOff = [
    { value: false, label: 'Off' },
    { value: true, label: 'On' },
  ]
  const setting = (name, title, group, more = {}) => ({
    name,
    title,
    does: '',
    group,
    value: false,
    default: false,
    choices: onOff,
    needs: null,
    ready: true,
    only_when: null,
    command: null,
    ...more,
  })
  const settings = [
    setting('wap.enabled', 'Check new data before anyone sees it', 'runs', {
      does: 'Loads go to a private copy first, and go live when their checks pass.',
    }),
    setting('wap.require_approval', 'Ask a person first', 'runs', {
      does: 'Every load waits until someone approves it.',
      needs: 'wap.enabled',
      ready: false,
    }),
    setting('trino.audit_log', 'Keep a record of every question', 'ask', {
      choices: [
        { value: false, label: 'No' },
        { value: { retention_days: 90 }, label: 'For 90 days' },
        { value: true, label: 'For good' },
      ],
    }),
    setting(
      'terminal.enabled',
      'Let administrators open a terminal',
      'security',
      {
        does: 'A shell of the person who started phlo, on the Terminal page.',
        command: 'phlo settings set terminal.enabled=true',
      },
    ),
  ]
  const home = { ...inProject }
  const catalogue = {
    service: null,
    database: null,
    services: [
      {
        name: 'motherduck',
        title: 'MotherDuck',
        token_help: 'Make one with read and write access in MotherDuck.',
        token_url: 'https://app.motherduck.com/settings/tokens',
        changes: ['Queries take some seconds longer.'],
        stays: ['DuckDB answers on this computer, as before.'],
      },
    ],
  }
  const lake = {
    problem: null,
    keep_days: 7,
    tables: [
      tableSize('silver.stock_levels', 3_100_000_000, 12, 9_600_000_000),
      tableSize('raw.till_scans', 6_200_000_000, 2_114, 1_900_000_000),
      tableSize('gold.sales_by_day', 48_000_000, 1, 0),
    ],
    loose_bytes: 0,
    loose_files: 0,
    one_history: false,
    problems: [],
  }
  const looks = {
    'storage.look': () => ({
      lake,
      disk,
      places,
      home,
      catalogue,
      problems: [],
    }),
    'settings.look': () => ({ settings, branches: true }),
    'settings.set.look': () => ({
      restarts: ['dagster', 'phlo-api'],
      starts: [],
      stops: [],
      files: [
        {
          path: 'phlo.yaml',
          before: 'name: shop\ninclude:\n  - config/*.yaml\n',
          after:
            'name: shop\ninclude:\n  - config/*.yaml\nwap:\n  enabled: true\n',
        },
        {
          path: 'config/alerts.yaml',
          before: 'alerts:\n  events: [run_failed]\n',
          after: 'alerts:\n  events: [run_failed, check_failed]\n',
        },
      ],
    }),
    'secrets.look': () => secrets,
    'alerts.look': () => ({
      places: [
        { name: 'observatory', label: 'Here in Observatory', fields: [] },
      ],
    }),
    'moves.look': () => moves,
    'backups.look': () => backups,
    'upgrades.look': () => upgrades,
    'tools.look': () => ({ tools }),
    'tools.add.look': () =>
      change({
        starts: [service('superset')],
        packages: ['phlo-superset'],
        passwords: ['SUPERSET_SECRET_KEY'],
        restarts: [service('dagster')],
      }),
    'tools.remove.look': () => change({ stops: [service('superset')] }),
  }
  const services = [
    onHost('warehouse', 'Answers queries on your tables', []),
    onHost('reports', 'Draws charts from your tables', ['warehouse']),
  ]
  const turn = (names, to) =>
    services
      .filter((one) => names.includes(one.service))
      .forEach((one) => Object.assign(one, to))
  const does = {
    'agents.set': () => undefined,
    'services.stop': ({ services: names }) => turn(names, down),
    'services.start.chosen': ({ services: names }) => turn(names, running),
    'storage.use.r2': ({ address, folder }) =>
      Object.assign(home, {
        url: `s3://${address.split('/').at(-1)}/${folder ?? 'shop'}/`,
        place: `s3://${address.split('/').at(-1)}/${folder ?? 'shop'}/ at ${new URL(address).origin}`,
        in_project: false,
      }),
    'storage.use.here': () => Object.assign(home, inProject),
    'storage.use.catalogue': ({ service, database }) =>
      Object.assign(catalogue, {
        service,
        database: database ?? 'shop',
      }),
    'storage.use.catalogue.back': () =>
      Object.assign(catalogue, { service: null, database: null }),
    'storage.tidy': ({ tables }) =>
      lake.tables
        .filter(({ table }) => tables.includes(table))
        .forEach((one) =>
          Object.assign(one, tableSize(one.table, one.bytes, 48, 0)),
        ),
    'settings.set': ({ changes }) => {
      for (const change of changes) {
        const [name, value] = change.split(/=(.*)/s)
        const one = settings.find((known) => known.name === name)
        one.value = value ? JSON.parse(value) : one.default
      }
    },
    'secrets.swap': ({ names }) =>
      secrets.secrets
        .filter(({ name }) => names.includes(name))
        .forEach((one) => Object.assign(one, { changed_at: now() })),
    'secrets.set': ({ name }) =>
      secrets.secrets.push(
        secret(name, {
          description: null,
          made_by: 'you',
          swap: 'no',
          changed_at: now(),
        }),
      ),
    'moves.go': ({ to }) => {
      moves.moves.unshift({
        id: String(moves.moves.length + 1),
        source: moves.stack,
        target: to,
        state: 'completed',
        started_at: now(),
        finished_at: now(),
        error: null,
        tables: 7,
        rows: 48_000,
        views_not_made: [],
        can_undo: true,
      })
      moves.stack = to
    },
    'tools.add': () => Object.assign(superset, { added: true, running: true }),
    'tools.remove': () =>
      Object.assign(superset, { added: false, running: false }),
    'backups.create': () =>
      backups.backups.unshift({
        backup_id: `backup-${backups.backups.length + 1}`,
        readable: true,
        created_at: now(),
        reason: 'manual',
        phlo_version: upgrades.release,
        size_bytes: 86_000_000_000,
        has_settings: true,
        checked: { at: now(), ok: true, problems: [] },
      }),
    'backups.schedule.on': ({ cron, keep_days: days }) =>
      Object.assign(backups, {
        schedule: {
          state: 'never_run',
          why_not: null,
          schedule: cron,
        },
        keep_days: days,
      }),
    'upgrades.plan': () =>
      Object.assign(upgrades, {
        plan: plan(),
        looked: { at: now(), newest: '0.21.0' },
      }),
    'upgrades.apply': () =>
      Object.assign(upgrades, {
        release: '0.21.0',
        plan: null,
        upgrades: [upgraded()],
      }),
  }
  const jobs = []
  /** What phlo does by itself. */
  const upkeep = () => {
    const { schedule: cron = null } = backups.schedule
    const job = (name, title, kind, more) => ({
      name,
      title,
      about: `${title}, at its time.`,
      kind,
      next_at: more.cron && now(),
      elsewhere: null,
      going: null,
      last: null,
      ...more,
    })
    return {
      running: true,
      enabled: true,
      timezone: 'UTC',
      jobs: [
        job('updates', 'Look for a phlo update', 'upgrades.check', {
          cron: '0 7 * * *',
          when: 'every day at 07:00',
          usual: '0 7 * * *',
        }),
        job('backups', 'Back up the lakehouse', 'backups.run', {
          cron,
          when: cron && 'every day at 02:00',
          usual: '0 2 * * *',
        }),
        job('tidy', 'Tidy the tables', 'storage.tidy.all', {
          cron: null,
          when: null,
          usual: '0 4 * * 0',
        }),
        job('old-data', 'Delete old data', 'retention.run', {
          cron: '17 3 * * *',
          when: 'every day at 03:17',
          usual: '17 3 * * *',
        }),
      ],
      watches: [
        ['look-into', 'Look into new problems', 'assistant'],
        ['make-issues', 'Make issues', null],
        ['close-issues', 'Close issues', 'make-issues'],
      ].map(([name, title, lacks]) => ({
        name,
        title,
        about: `${title}, when there is a reason.`,
        when: null,
        settings: null,
        lacks,
        last: null,
      })),
      update:
        upgrades.release === '0.21.0'
          ? null
          : { now: upgrades.release, newest: '0.21.0' },
    }
  }

  return (method, url, body) => {
    const about = url.pathname.replace('/api/v1', '')
    const helper = { running: true, version: upgrades.release }
    if (about === '/upkeep') return upkeep()
    const look = about.replace('/host-looks/', '')
    if (Object.hasOwn(looks, look))
      return {
        helper,
        seen_at: now(),
        looking: false,
        said: null,
        result: looks[look](),
      }
    if (about === '/host-jobs' && method === 'POST') {
      const { kind, details } = JSON.parse(body)
      if (!Object.hasOwn(does, kind)) return undefined
      does[kind](details)
      jobs.unshift({
        id: String(jobs.length + 1).padStart(32, '0'),
        kind,
        title: kind,
        // The real one leaves out what is secret.
        details: toldOf(details),
        asked_by: 'sam',
        asked_at: now(),
        started_at: now(),
        left_alone: false,
        said: null,
        result: null,
        ...goes,
      })
      return jobs[0]
    }
    if (about === '/work') {
      const items = jobs.map((job) => ({
        ...workItem,
        id: job.id,
        job: { ...job },
      }))
      const answer = {
        env: url.searchParams.get('env'),
        observed_at: now(),
        helper,
        runs_known: true,
        items: items.map((item) => ({
          ...item,
          asked_at: item.job.asked_at,
          over: item.job.state !== 'running',
        })),
      }
      // Whoever looks sees it go on once, and then that it is over.
      jobs.forEach(end)
      return answer
    }
    if (about === '/host-services') return { seen_at: now(), items: services }
    if (about === '/host-jobs') return { helper, items: jobs }
    const job = jobs.find(({ id }) => about.startsWith(`/host-jobs/${id}`))
    if (!job) return undefined
    const answer = { ...job, lines: ['Doing it'] }
    end(job)
    return answer
  }
}
