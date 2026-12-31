/** Repeatable authenticated smoke against the production Node bundle and HTTP fixture. */
import assert from 'node:assert/strict'
import { execFile, spawn } from 'node:child_process'
import { mkdirSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { promisify } from 'node:util'
import { startApiFixture } from './api-fixture.mjs'
import { installedPages } from './installed-fixture.mjs'
import { uploadId } from './file-table-fixture.mjs'
import { packagePages } from './packages-fixture.mjs'

const session = `smoke-${process.pid}`
const artifactDir = resolve(
  process.env.SMOKE_ARTIFACT_DIR ?? '../../../../.artifacts/998-browser',
)
mkdirSync(artifactDir, { recursive: true })
const fixture = await startApiFixture()
const port = process.env.SMOKE_PORT ?? '3109'
const base = `http://127.0.0.1:${port}`
const app = spawn(process.execPath, ['.output/server/index.mjs'], {
  env: {
    ...process.env,
    PORT: port,
    HOST: '127.0.0.1',
    PHLO_API_URL: fixture.url,
  },
  stdio: ['ignore', 'pipe', 'pipe'],
})
let logs = ''
app.stdout.on('data', (data) => {
  logs += data
})
app.stderr.on('data', (data) => {
  logs += data
})

/** Whether React runs the page. Before that, its buttons are there and do nothing. */
const ready = `Object.keys(document.querySelector('main') ?? {}).some((key) => key.startsWith('__react'))`

async function browser(...args) {
  const { stdout } = await promisify(execFile)(
    'agent-browser',
    ['--session', session, ...args, '--json'],
    {
      encoding: 'utf8',
      timeout: 40_000,
    },
  )
  const result = JSON.parse(stdout)
  assert(result.success, result.error)
  if (args[0] === 'open') await browser('wait', '--fn', ready)
  return result.data
}
async function capture(name) {
  await browser('screenshot', resolve(artifactDir, `${name}.png`))
}

/** From Home to the line that says why a load failed, and back. */
async function followFailure() {
  // The reason and its newest lines are beside the list already.
  await browser('wait', '--text', 'warehouse did not answer after 30 s')
  await capture('01c-cause')
  await browser('find', 'role', 'link', 'click', '--name', 'All lines')
  await browser('wait', 'ol[aria-label="Log lines"] > li')
  const shown = `document.querySelectorAll('ol[aria-label="Log lines"] > li').length`
  assert.equal((await browser('eval', shown)).result, 100)
  assert.match(
    (await browser('get', 'text', 'main')).text,
    /1,200 lines, 1 error/,
  )
  await capture('01d-run-log')
  await browser('open', `${base}/?env=staging`)
  await browser('wait', '--text', 'holding up 2 of 7 tables')
}

/** Hundreds of days are one line of Runs, and one page. */
async function followLoad() {
  await browser('open', `${base}/runs/loads/two-years?env=staging`)
  await browser('wait', '--text', 'Loading 725 days')
  const { text } = await browser('get', 'text', 'main')
  assert.match(text, /1 failed/)
  assert.match(text, /Stop the load/)
  await capture('01e-load')
  await browser('open', `${base}/?env=staging`)
  await browser('wait', '--text', 'holding up 2 of 7 tables')
}

/** Drags the line beside the list, over the rows and links that lie there, and loads again. */
async function widenList() {
  const width = async () =>
    (
      await browser(
        'eval',
        `Math.round(document.querySelector('[role="separator"][aria-label="Width of the list"]').getBoundingClientRect().x)`,
      )
    ).result
  const from = await width()
  await browser('mouse', 'move', `${from + 4}`, '300')
  await browser('mouse', 'down')
  for (const by of [-60, 0, 60, 90])
    await browser('mouse', 'move', `${from + 4 + by}`, '300')
  await browser('mouse', 'up')
  assert.equal(await width(), from + 90)
  await browser('reload')
  await browser('wait', '--text', 'first order')
  assert.equal(await width(), from + 90)
}

/** Finds one table among hundreds and opens it, as someone who only knows part of its name. */
async function findTable() {
  await browser('open', `${base}/assets?env=staging`)
  await browser('wait', '--text', 'All 402')
  // There are too many for one page, so one domain is open at a time.
  await browser('wait', '--text', '3 domains, 1 to 100 of 134 in Finance')
  await browser('find', 'role', 'button', 'click', '--name', 'Sales 134 tables')
  await browser('wait', '--text', 'of 134 in Sales')
  await capture('01e-tables')
  await browser(
    'fill',
    'input[placeholder="Search names, columns and descriptions"]',
    'orders_7',
  )
  await browser('wait', '--fn', `location.search.includes('q=orders_7')`)
  // The address changes before the list does, and the table moves up when that shrinks.
  await browser('wait', '--text', '3 domains, 11 tables')
  await browser(
    'find',
    'role',
    'button',
    'click',
    '--name',
    'orders_7',
    '--exact',
  )
  await browser('wait', '--text', 'Is it up to date?')
  await browser('wait', '--text', 'first order')
  await capture('01f-table')
  await widenList()
  await browser('open', `${base}/map?env=staging&table=orders_7`)
  await browser('wait', '--text', 'Uses it directly')
  await capture('01g-map')
  await browser('open', `${base}/?env=staging`)
  await browser('wait', '--text', 'holding up 2 of 7 tables')
}

/** What shows of the search box stays inside it, however narrow the menu is. */
async function narrowMenu() {
  const spills = `(() => {
    const root = document.documentElement.style
    const box = document.querySelector('[data-check="menu"] button[title^="Search or do"]')
    const line = box.lastElementChild
    const wide = [200, 212, 236, 248, 300, 420].filter((width) => {
      root.setProperty('--size-menu', width + 'px')
      const { right } = line.getBoundingClientRect()
      return (
        box.scrollWidth > box.clientWidth ||
        [...line.children].some((part) => part.getBoundingClientRect().right > right + 0.5)
      )
    })
    root.removeProperty('--size-menu')
    return JSON.stringify(wide)
  })()`
  assert.equal((await browser('eval', spills)).result, '[]')
}

/** Two pages beside each other, in a pane of their own each, also after loading again. */
async function openBeside() {
  const panes = async () =>
    (
      await browser(
        'eval',
        `JSON.stringify([...document.querySelectorAll('[data-pane]')].map((one) => one.getAttribute('aria-label')))`,
      )
    ).result
  const both = JSON.stringify(['Tables', 'Runs'])
  await browser('open', `${base}/assets?env=staging`)
  await browser('wait', '--text', 'All 402')
  // It can be pressed once the page knows how much room there is.
  const open = '[aria-label="Open a page beside this one"]:enabled'
  await browser('wait', open)
  await browser('click', open)
  await browser('wait', '[aria-label="Search"]')
  await browser('fill', '[aria-label="Search"]', 'All runs')
  await browser('press', 'Enter')
  await browser('wait', '--text', 'What it holds up')
  assert.equal(await panes(), both)
  await capture('01f2-beside')
  await browser('reload')
  await browser('wait', '--text', 'What it holds up')
  assert.equal(await panes(), both)
  await browser('click', '[aria-label="Close Runs"]')
  await browser(
    'wait',
    '--fn',
    `!document.querySelector('[role="region"][data-pane]')`,
  )
  await browser('open', `${base}/?env=staging`)
  await browser('wait', '--text', 'holding up 2 of 7 tables')
}

/** Branches is there when something keeps them, with what that can do, and nowhere without. */
async function openCapabilityPage() {
  const inMenu = `Boolean(document.querySelector('[data-check="menu"] a[href^="/branches"]'))`
  await browser('open', `${base}/branches?env=staging`)
  await browser('wait', '--text', 'There is no page here')
  assert.equal((await browser('eval', inMenu)).result, false)

  fixture.controls.branches = true
  await browser('open', `${base}/query?env=staging`)
  await browser('wait', '--fn', inMenu)
  await browser('click', '[data-check="menu"] a[href^="/branches"]')
  await browser('wait', '--text', 'new-prices')
  await browser('open', `${base}/branches?env=staging&branch=new-prices`)
  await browser('wait', '--text', 'silver.prices')
  await browser('wait', '--text', 'Load the new prices')
  const words = `document.querySelector('main').innerText`
  assert.match((await browser('eval', words)).result, /Merge[\s\S]*Delete/)
  assert.doesNotMatch(
    (await browser('eval', words)).result,
    /Rebase|Its columns/,
  )
  await capture('01f3-page-of-a-capability')
  fixture.controls.branches = false
  await withNothingInstalled()
}

/** Without an engine, a transformer or something that draws reports, nothing leads to their pages. */
async function withNothingInstalled() {
  const pages = ['query', 'notebooks', 'reports', 'models', 'changes']
  const leadThere = `JSON.stringify(${JSON.stringify(pages)}.filter((page) => document.querySelector('a[href^="/' + page + '"]')))`
  // The menu opens one area at a time. Each page is ready when this is there.
  const areas = [
    ['', '--text', 'holding up 2 of 7 tables'],
    ['assets', '--text', 'All 402'],
    ['terminal', '[data-check="menu"] a[href^="/terminal"]'],
  ]
  const links = async () => {
    const found = new Set()
    for (const [path, ...ready] of areas) {
      await browser('open', `${base}/${path}?env=staging`)
      await browser('wait', ...ready)
      for (const page of JSON.parse((await browser('eval', leadThere)).result))
        found.add(page)
    }
    return pages.filter((page) => found.has(page))
  }
  assert.deepEqual(await links(), pages)
  fixture.controls.bare = true
  assert.deepEqual(await links(), [])
  await capture('01f4-nothing-installed')
  for (const page of pages) {
    await browser('open', `${base}/${page}?env=staging`)
    await browser('wait', '--text', 'There is no page here')
  }
  fixture.controls.bare = false
  await browser('open', `${base}/?env=staging`)
  await browser('wait', '--text', 'holding up 2 of 7 tables')
}

/** The pages of packages are nowhere without their package, and work as one of Observatory's own. */
async function openPagesOfPackages() {
  for (const { extension, tour } of packagePages) {
    const [{ path }] = extension.manifest.ui.routes
    await browser('open', `${base}${path}/any?env=staging`)
    await browser('wait', '--text', 'There is no page here')
    fixture.controls.packages = true
    await tour({ browser, capture, base })
    fixture.controls.packages = false
  }
  await browser('open', `${base}/?env=staging`)
  await browser('wait', '--text', 'holding up 2 of 7 tables')
}

/** The bell says that something is unread, and its list says why loads fail. */
async function readNotifications() {
  await browser('wait', '[aria-label="Notifications, some unread"]')
  await browser('click', '[data-check="notifications"]')
  await browser('wait', '--text', 'See what to check')
  await capture('01g2-notifications')
  await browser('press', 'Escape')
}

/** From a file to a table, and on to the row that stops the next load. */
async function makeTable() {
  const press = (name) =>
    browser('find', 'role', 'button', 'click', '--name', name)
  await browser('open', `${base}/file-tables/new?env=staging`)
  await browser('wait', '--text', 'Make a table from a file')
  await browser(
    'open',
    `${base}/file-tables/new?env=staging&upload=${uploadId}`,
  )
  await browser('wait', '--text', 'phlo read 200 orders and has 1 question')
  await capture('01h-read-file')
  await press('Yes, day first')
  await press('Load 200 orders')
  await browser('wait', '--text', 'Your table orders is ready')
  await capture('01i-first-table')
  await browser('open', `${base}/file-tables/orders/keep?env=staging`)
  await press('Practise fixing one now')
  await browser('wait', '--text', 'Your table orders is ready')
  await browser('open', `${base}/file-tables/orders/fix?env=staging`)
  await browser('wait', '--text', 'one has no country')
  await capture('01j-fix-row')
  await browser('open', `${base}/?env=staging`)
  await browser('wait', '--text', 'holding up 2 of 7 tables')
}

/** Changes a model, sees what it does on a copy, puts it live and undoes it. */
async function changeModel() {
  const press = (name) =>
    browser('find', 'role', 'button', 'click', '--name', name, '--exact')
  await browser('open', `${base}/models?env=staging`)
  await browser('wait', '--text', '2 tables made with SQL')
  await browser('open', `${base}/models?env=staging&model=orders_7`)
  await browser('wait', '.cm-content')
  await capture('01k-model')
  await browser('click', '.cm-content')
  await browser('press', 'Control+A')
  await browser('press', 'Backspace')
  await browser('type', '.cm-content', 'select id, note from raw.orders')
  await press('Try it')
  await browser('wait', '--text', 'Built from them')
  assert.match((await browser('get', 'url')).url, /\/changes\/orders_7-1/)
  assert.match((await browser('get', 'text', 'main')).text, /orders_8/)
  await capture('01l-tried')
  await press('Put it live')
  await browser('wait', '--text', 'This is what goes live')
  await browser('wait', '--text', 'What stays the same')
  await capture('01m-put-live')
  await press('Put it live')
  await browser('wait', '--text', 'It is live')
  await press('Undo it')
  await browser('wait', '--text', 'What stays the same')
  await browser(
    'eval',
    `Array.from(document.querySelectorAll('[role=dialog] button')).find((button) => button.textContent.trim() === 'Undo it').click()`,
  )
  await browser('wait', '--text', 'Undone')
  await capture('01n-undone')
  const steps = fixture.requests
    .filter(
      ({ method, path }) => method === 'POST' && path.includes('/changes'),
    )
    .map(({ path }) => path.split('/').at(-1))
  assert.deepEqual(steps, ['changes', 'try', 'live', 'undo'])
  await browser('open', `${base}/?env=staging`)
  await browser('wait', '--text', 'holding up 2 of 7 tables')
}

/** Backs the lakehouse up, plans it for every day, upgrades it, moves it, and adds a tool. */
async function lookAfter() {
  const press = (name) =>
    browser('find', 'role', 'button', 'click', '--name', name, '--exact')
  const confirm = async (name) => {
    await browser('wait', '--text', 'What stays the same')
    await browser(
      'eval',
      `Array.from(document.querySelectorAll('[role=dialog] button')).find((button) => button.textContent.trim() === '${name}').click()`,
    )
  }
  const fill = (label, words) => browser('find', 'label', label, 'fill', words)
  await browser('open', `${base}/backups?env=staging`)
  await browser('wait', '--text', 'You cannot go back yet')
  await press('Back up now')
  await confirm('Back up now')
  await browser('wait', '--text', 'The lakehouse is backed up')
  await press('Close')
  await browser('wait', '--text', 'You can go back to')
  await press('Back up every day')
  await confirm('Back up every day')
  await browser('wait', '--text', 'A backup is made every day at 02:00')
  await press('Close')
  await browser('wait', '--text', 'Kept for 14 days')
  await capture('01o-backups')
  await browser('open', `${base}/upkeep?env=staging`)
  await browser('wait', '--text', 'phlo 0.21.0 is out')
  await browser('wait', '--text', 'Every day at 02:00')
  await capture('01o-upkeep')
  await browser('open', `${base}/backups?env=staging`)
  await press('Go back')
  await browser('wait', '--text', 'so that I can change my mind')
  await capture('01p-go-back')
  await browser('open', `${base}/upgrades?env=staging`)
  // Opening the page is enough to look for a newer phlo.
  await browser('wait', '--text', 'This lakehouse runs 0.20.0')
  await browser('wait', '--text', 'Try a model change on a private copy')
  await capture('01q-upgrade')
  await press('Upgrade to 0.21.0')
  await confirm('Upgrade now')
  await browser('wait', '--text', 'This lakehouse runs phlo 0.21.0 now')
  await capture('01q-upgraded')
  await browser('find', 'role', 'link', 'click', '--name', 'Go to Upgrades')
  await browser('wait', '--text', 'phlo is up to date')
  await browser('wait', '--text', '7 tables checked')
  await capture('01r-upgraded')
  await browser('open', `${base}/upgrades/move?env=staging`)
  await browser('wait', '--text', 'This lakehouse is a pond')
  await capture('01v-move')
  await press('Move to a lake')
  await confirm('Move now')
  await browser('wait', '--text', 'This lakehouse is a lake now')
  await browser('open', `${base}/upgrades/move?env=staging`)
  await browser('wait', '--text', 'Moves before')
  await capture('01w-moved')
  await browser('open', `${base}/tools?env=staging`)
  await browser('wait', '--text', '3 more you can add')
  await capture('01s-tools')
  await browser('open', `${base}/tools?env=staging&pick=superset`)
  await browser('wait', '--text', 'phlo-superset')
  await capture('01t-add-a-tool')
  await press('Add Superset')
  await browser('wait', '--text', 'Superset is added')
  await browser('wait', '--text', '1 added, 2 more you can add')
  await capture('01u-tool-added')
  assert.match(
    (await browser('get', 'text', '[aria-labelledby=tools-heading]')).text,
    /Reports/,
  )
  await browser('open', `${base}/open/reports?env=staging`)
  await browser('wait', '--text', 'Reports only opens in a tab of its own')
  await capture('01v-another-tool')
  await browser('open', `${base}/services?env=staging&pick=warehouse`)
  await browser('wait', '--text', '2 of 2 working')
  await press('Stop')
  await browser('wait', '--text', 'reports needs it')
  await capture('01ta-stop-a-service')
  await confirm('Stop warehouse')
  await browser('wait', '--text', 'warehouse stopped')
  await press('Show more of it')
  await browser('wait', '--text', 'Start the services')
  await capture('01tc-bar')
  await press('Close')
  await browser('wait', '--text', '1 of 2 working, 1 stopped')
  await capture('01tb-stopped-service')
  await press('Start')
  await confirm('Start warehouse')
  await browser('wait', '--text', 'warehouse started')
  await press('Close')
  await browser('wait', '--text', '2 of 2 working')
  await browser('open', `${base}/passwords?env=staging`)
  await browser('wait', '--text', 'older than 90 days')
  await capture('01x-passwords')
  await press('Swap the 1 old one')
  await confirm('Swap it')
  await browser('wait', '--text', 'It has a new value')
  await press('Close')
  await browser('wait', '--text', 'just now')
  await press('Add a key')
  await browser('find', 'label', 'Its name', 'fill', 'github_token')
  await browser('find', 'label', 'Its value', 'fill', 'not-a-real-key')
  await confirm('Add it')
  await browser('wait', '--text', 'It is saved')
  await press('Close')
  await browser('wait', '--text', 'GITHUB_TOKEN')
  await capture('01y-key-added')
  await browser('open', `${base}/settings?env=staging`)
  await browser('wait', '--text', 'Check new data before anyone sees it')
  await browser(
    'find',
    'role',
    'switch',
    'click',
    '--name',
    'Check new data before anyone sees it',
  )
  await browser('wait', '--text', '1 change is not saved')
  await press('Save')
  await browser('wait', '--text', 'dagster and phlo-api restart')
  await confirm('Save')
  await browser('wait', '--text', 'The settings are saved')
  await press('Close')
  await browser('wait', '--text', 'Go back to how it was')
  await capture('01za-settings')
  await browser('open', `${base}/storage?env=staging`)
  await browser('wait', '--text', 'raw.till_scans')
  await capture('01zb-storage')
  await press('Tidy it')
  await confirm('Tidy')
  await browser('wait', '--text', 'is tidy.')
  await press('Close')
  await browser('wait', '--text', 'There is nothing to gain')
  await capture('01zc-tidied')
  await press('Move the files')
  await fill(
    'Address of the bucket',
    'https://0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com/lake',
  )
  await fill('Access key', 'key-id')
  await fill('Secret key', 'key-secret')
  await capture('01zc-move-files')
  await confirm('Try it and move the files')
  await browser('wait', '--text', 'The tables use the files in the new place')
  await press('Close')
  await browser('wait', '--text', 'Table files in s3://lake/shop/')
  await press('Use MotherDuck')
  await fill('Access token', 'a-token')
  await capture('01zc-use-motherduck')
  await confirm('Try it and move the catalogue')
  await browser('wait', '--text', 'The catalogue is in MotherDuck.')
  await press('Close')
  await browser('wait', '--text', 'Catalogue in MotherDuck, as shop')
  await press('MotherDuck')
  await capture('01zc-leave-motherduck')
  await confirm('Bring it back')
  await browser('wait', '--text', 'The catalogue is in the project again.')
  await press('Close')
  await browser('open', `${base}/system-health?env=staging`)
  await browser('wait', '--text', '31 GB free of 500 GB')
  await capture('01zd-system-health')
  await typeInTerminal()
  const asked = fixture.requests
    .filter(
      ({ method, path }) => method === 'POST' && path === '/api/v1/host-jobs',
    )
    .map(({ body }) => JSON.parse(body).kind)
  assert.deepEqual(asked, [
    'backups.create',
    'backups.schedule.on',
    'upgrades.plan',
    'upgrades.apply',
    'moves.go',
    'tools.add',
    'services.stop',
    'services.start.chosen',
    'secrets.swap',
    'secrets.set',
    'settings.set',
    'storage.tidy',
    'storage.use.r2',
    'storage.use.catalogue',
    'storage.use.catalogue.back',
  ])
  await browser('open', `${base}/?env=staging`)
  await browser('wait', '--text', 'holding up 2 of 7 tables')
}

/** Opens a terminal, takes it to another page, and types a command from there. */
async function typeInTerminal() {
  const press = (name) =>
    browser('find', 'role', 'button', 'click', '--name', name, '--exact')
  const typed = () =>
    fixture.requests
      .filter(({ path }) => /^\/api\/v1\/host-terminals\/.*\/input$/.test(path))
      .map(({ body }) => JSON.parse(body).typed ?? '')
      .join('')
  await browser('open', `${base}/terminal?env=staging`)
  await browser('wait', 'canvas')
  await press('phlo status')
  for (let tries = 0; tries < 50 && !typed().includes('phlo status'); tries++)
    await new Promise((resolve) => setTimeout(resolve, 100))
  assert.match(typed(), /phlo status/)
  await capture('01zd-terminal')
  await press('Keep it below other pages')
  await browser('wait', '--text', 'holding up 2 of 7 tables')
  await browser('wait', 'canvas')
  await capture('01ze-terminal-below')
  await press('Close Terminal 1')
  await browser('wait', '--fn', '!document.querySelector("canvas")')
}

/** Gives someone another role, and adds someone. */
/** The page behind a dialog can show the result before the dialog is gone. */
const dialogClosed = () =>
  browser('wait', '--fn', `!document.querySelector('[role="dialog"]')`)

async function decideAccess() {
  const press = (name) =>
    browser('find', 'role', 'button', 'click', '--name', name, '--exact')
  await browser('open', `${base}/people?env=staging&pick=person:grace`)
  await browser('wait', '--text', 'only some of them')
  await capture('01z-people')
  await press('Change the role')
  await browser('find', 'role', 'checkbox', 'click', '--name', 'Operator')
  await browser('wait', '--text', 'GRANT ROLE operator TO USER grace;')
  await capture('01z-roles')
  await press('Change it')
  await browser('wait', '--text', 'Analyst, Viewer, Operator')
  await dialogClosed()
  await press('Add someone')
  await browser(
    'find',
    'label',
    'Their email address or user name',
    'fill',
    'margaret@example.com',
  )
  await capture('01z-add')
  await press('Add them')
  await browser('wait', '--text', 'margaret@example.com')
  await dialogClosed()
}

/** Has phlo look at every table, hides what it is sure of, and says that a column is fine. */
async function hidePersonalData() {
  const press = (name) =>
    browser('find', 'role', 'button', 'click', '--name', name, '--exact')
  await browser('open', `${base}/personal-data?env=staging`)
  await browser('wait', '--text', 'went by the names of the columns')
  await press('Look at every table')
  await browser('wait', '--text', 'raw.till_scans')
  await capture('01zf-personal-data')
  await press('Hide 2 columns')
  await browser('wait', '--text', 'EXCEPT ROLE admin;')
  await capture('01zf-hide')
  await press('Hide them')
  await dialogClosed()
  await browser('wait', '--text', '3 columns to decide about')
  await press('staging.stg_orders')
  await browser('wait', '--text', 'customer_name')
  await press('Not personal data')
  await press('Stop suggesting it')
  await dialogClosed()
  await browser('wait', '--text', '2 columns to decide about')
}

/** Approves what an agent asked for up to the step that deletes, stops there, and undoes another. */
async function decideForAgents() {
  const press = (name) =>
    browser('find', 'role', 'button', 'click', '--name', name, '--exact')
  await browser('open', `${base}/requests?env=staging`)
  await browser('wait', '--text', 'revenue counts VAT')
  await capture('01zg-agent-requests')
  await press('Do all 3 steps')
  await browser('wait', '--text', 'Go on with step 3')
  await press('Stop here')
  await browser('wait', '--text', 'Whoever asked can read this')
  await press('Stop here')
  await browser('wait', '--text', '2 requests to decide about')
  await press('Describe a table')
  await browser('wait', '--text', 'The number on the bill')
  await press('Undo it')
  await browser('wait', '--text', 'grace took it back')
  await browser('open', `${base}/requests?env=staging&show=permissions`)
  await browser('wait', '--text', 'Go back to an earlier version of a table')
  await capture('01zg-agent-permissions')
}

try {
  let ready = false
  for (let attempt = 0; attempt < 100; attempt++) {
    if (app.exitCode !== null) throw new Error(`Built app exited: ${logs}`)
    try {
      await fetch(base)
      ready = true
      break
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 100))
    }
  }
  assert(ready, 'Built app did not listen')
  await browser(
    '--headers',
    JSON.stringify({ Authorization: 'Bearer browser-smoke-user' }),
    'open',
    `${base}/?env=staging`,
  )
  await browser('set', 'viewport', '1280', '800', '2')
  await browser('wait', '--text', 'holding up 2 of 7 tables')
  assert.equal((await browser('get', 'text', 'h1')).text, 'Home')
  assert.match(
    (await browser('get', 'text', 'main')).text,
    /holding up 2 of 7 tables/,
  )
  await capture('01-startup')
  await followFailure()
  await followLoad()
  await findTable()
  await narrowMenu()
  await openBeside()
  await openCapabilityPage()
  await openPagesOfPackages()
  await readNotifications()
  await makeTable()
  await changeModel()
  await lookAfter()
  await decideAccess()
  await hidePersonalData()
  await decideForAgents()
  const before = fixture.requests.length
  // Navigate through the real application link, not a direct route load.
  fixture.controls.delayMs = 1_500
  await browser(
    'click',
    'nav[aria-label="Primary navigation"] a[href="/query?env=staging"]',
  )
  await browser('wait', '[aria-label="Loading"][aria-busy="true"]')
  await capture('01b-loading')
  await browser('wait', '.cm-content')
  fixture.controls.delayMs = 0
  assert.match((await browser('get', 'url')).url, /\/query\?env=staging/)
  await browser('click', '.cm-content')
  await browser('press', 'Control+A')
  await browser('press', 'Backspace')
  await browser('type', '.cm-content', 'SELECT 7 AS answer')
  await browser('find', 'role', 'button', 'click', '--name', 'Run', '--exact')
  await browser('wait', 'table[aria-label="Query results"] tbody')
  assert.equal(
    (
      await browser(
        'eval',
        `document.querySelector('table[aria-label="Query results"] tbody').rows.length`,
      )
    ).result,
    1,
  )
  assert.match(
    (await browser('get', 'text', 'table[aria-label="Query results"]')).text,
    /answer\s+1\s+7/i,
  )
  // The type is said when someone points at the heading.
  assert.match(
    (
      await browser(
        'eval',
        `document.querySelector('table[aria-label="Query results"] th:last-child').title`,
      )
    ).result,
    /bigint/,
  )
  await capture('02-query')
  await browser('click', '.cm-content')
  await browser('press', 'Control+A')
  await browser('press', 'Backspace')
  await browser('type', '.cm-content', 'SELECT denied')
  await browser('find', 'role', 'button', 'click', '--name', 'Run', '--exact')
  await browser('wait', '--text', 'Your account does not have permission')
  assert.equal(
    (
      await browser(
        'eval',
        `document.querySelectorAll('table[aria-label="Query results"]').length`,
      )
    ).result,
    0,
  )
  await capture('03-permission-error')
  const mutations = fixture.requests
    .slice(before)
    .filter((req) => req.method === 'POST' && req.path === '/api/v1/queries')
  assert.equal(mutations.length, 2)
  assert(
    mutations.every(
      (req) =>
        req.authorization === 'Bearer browser-smoke-user' &&
        req.env === 'staging',
    ),
  )
  assert.equal(JSON.parse(mutations[0].body).sql, 'SELECT 7 AS answer')
  assert.equal(JSON.parse(mutations[1].body).sql, 'SELECT denied')

  // These are controlled HTTP failures, not evidence about a deployed backend.
  const storageFailure = {
    status: 503,
    body: {
      error: {
        code: 'backend_unavailable',
        message:
          'Its storage schema is unavailable. Apply the API schema migrations, then check again.',
      },
    },
  }
  fixture.controls.overrides.set('/api/v1/problems', storageFailure)
  fixture.controls.overrides.set('/api/v1/run-activity', storageFailure)
  await browser('open', `${base}/?env=staging`)
  await browser('wait', '--text', 'Runs unavailable')
  await browser('click', 'main > details > summary')
  assert.match(
    (await browser('get', 'text', 'main')).text,
    /Reference: fixture-readiness-1129/,
  )
  await browser('open', `${base}/sources?env=staging`)
  await browser('wait', '--text', 'warehouse_orders')
  await capture('04-schema-failure-independent-data')

  fixture.controls.overrides.set('/api/v1/environments', {
    body: {
      items: [
        { env: 'staging', status: 'unavailable' },
        { env: 'prod', status: 'available' },
      ],
      default_environment: 'staging',
      timezone: 'UTC',
      audited: false,
      capability_pages: installedPages,
    },
  })
  await browser('open', `${base}/`)
  await browser('wait', '--text', 'Runs unavailable')
  assert.match((await browser('get', 'url')).url, /env=staging/)
  await capture('04b-unavailable-default-retained')

  const catalogRequests = () =>
    fixture.requests.filter(
      (request) => request.path === '/api/v1/query/catalog',
    ).length
  const beforeSetup = catalogRequests()
  fixture.controls.overrides.set('/api/v1/readiness', {
    body: {
      env: 'staging',
      observed_at: new Date().toISOString(),
      correlation_id: 'fixture-readiness-1129',
      capabilities: {
        query_preview: [
          {
            state: 'disabled',
            reason_code: 'intentionally_disabled',
            message: 'Query preview is not configured.',
            remediation:
              'Provision a dedicated preview coordinator and check again.',
          },
        ],
        orchestration: [
          {
            state: 'unavailable',
            reason_code: 'code_location_unavailable',
            message: 'Configured code location is not loaded.',
            remediation:
              'Load the configured Dagster code location, then check again.',
          },
        ],
        problems: [
          {
            state: 'unavailable',
            reason_code: 'schema_missing',
            message: 'Required storage schema is missing or outdated.',
            remediation:
              'Apply the documented API schema migrations, then check again.',
          },
        ],
      },
    },
  })
  await browser('open', `${base}/query?env=staging`)
  await browser('wait', '--text', 'Queries can’t run here yet')
  assert.equal(
    catalogRequests(),
    beforeSetup,
    'Disabled preview must not request catalogs',
  )
  await capture('05-unconfigured-preview')
  await browser('open', `${base}/settings?env=staging`)
  await browser('wait', '--text', 'code_location_unavailable')
  assert.match((await browser('get', 'text', 'main')).text, /schema_missing/)
  await browser(
    'eval',
    `Array.from(document.querySelectorAll('[role=status]')).find((element) => element.textContent.startsWith('orchestration')).scrollIntoView({block:'center'})`,
  )
  await capture('06-missing-location-readiness')

  fixture.controls.overrides.clear()
  fixture.controls.overrides.set('/api/v1/services', {
    status: 502,
    body: {
      error: {
        code: 'bad_gateway',
        message: 'Service observations are unavailable.',
      },
    },
  })
  await browser('open', `${base}/?env=staging`)
  await browser('wait', '--text', 'Services unavailable')
  await browser('click', 'main > details > summary')
  assert.match(
    (await browser('get', 'text', 'main')).text,
    /holding up 2 of 7 tables/,
  )
  await capture('07-backend-outage')
  fixture.controls.overrides.clear()
  await browser(
    'find',
    'role',
    'button',
    'click',
    '--name',
    'Check again',
    '--exact',
  )
  await browser(
    'wait',
    '--fn',
    `!document.querySelector('main').textContent.includes('Services unavailable')`,
  )
  assert.match(
    (await browser('get', 'text', 'main')).text,
    /holding up 2 of 7 tables/,
  )
  await capture('08-recovered-without-restart')
  await browser('set', 'viewport', '390', '844', '2')
  assert.equal(
    (
      await browser(
        'eval',
        'document.documentElement.scrollWidth <= innerWidth',
      )
    ).result,
    true,
  )
  await capture('09-narrow-recovered')
  const failed = "Couldn't load this page"
  for (const [path, title, words] of [
    // A role for some tables may see no runs, and still opens the other pages.
    ['/api/v1/run-activity', 'Settings', /^(?!.*Couldn't load this page)/s],
    [
      '/api/v1/admin/settings',
      'Only admins see the settings',
      /Ask one of them/,
    ],
    ['/api/v1/readiness', failed, /Your account does not have permission/],
  ]) {
    fixture.controls.overrides.set(path, {
      status: 403,
      body: { error: { code: 'authorization_denied', message: 'Denied.' } },
    })
    await browser('open', `${base}/settings?env=staging`)
    await browser('wait', '--text', title)
    assert.match((await browser('get', 'text', 'body')).text, words)
    fixture.controls.overrides.clear()
  }
  writeFileSync(
    resolve(artifactDir, 'results.json'),
    JSON.stringify(
      {
        status: 'passed',
        checks: [
          'built startup',
          'navigation preserving staging',
          'finding one table among hundreds',
          'a model changed, tried, put live and undone',
          'a backup, a daily backup and an upgrade',
          'a setting changed',
          'query result',
          'permission failure without stale results',
          'Node bearer identity',
          'missing schema preserves independent data and navigation',
          'disabled preview skips catalog calls',
          'missing code location and schema readiness reasons',
          'backend outage retries visibly without process restart',
          'unavailable configured default retained without switching',
          'optional reads preserve explicit authorization failures',
        ],
        requests: fixture.requests.map(
          ({ authorization: _token, ...rest }) => rest,
        ),
      },
      null,
      2,
    ),
  )
  console.log(
    'PASS: built Node app startup, navigation, query, permission failure, staging and caller identity',
  )
} finally {
  try {
    await browser('close')
  } finally {
    app.kill('SIGTERM')
    fixture.server.closeAllConnections()
    await new Promise((resolve) => fixture.server.close(resolve))
    writeFileSync(resolve(artifactDir, 'app.log'), logs)
  }
}
