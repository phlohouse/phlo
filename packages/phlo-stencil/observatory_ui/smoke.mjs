/** What Observatory's browser smoke needs to open these pages: an API that has one form, and the tour. */
import assert from 'node:assert/strict'

const code = '/pages.js'

/** As `phlo_stencil.observatory_plugin` says it, which a test of the package compares. */
export const extension = {
  name: 'stencil',
  assets_base_path: '/api/v1/extensions/stencil/assets',
  enabled: true,
  manifest: {
    name: 'stencil',
    version: '0.1.0',
    ui: {
      routes: [
        {
          path: '/workbooks',
          module: code,
          export: 'WorkbookPage',
          whole_page: true,
          title: 'Excel workbooks',
          under: '/sources',
        },
        {
          path: '/workbooks/new',
          module: code,
          export: 'NewWorkbooks',
          whole_page: true,
          title: 'Tables from Excel workbooks',
          under: '/sources',
        },
      ],
      slots: [
        {
          slot_id: 'sources.tabs',
          module: code,
          export: 'WorkbookLayouts',
          tab: {
            name: 'workbooks',
            title: 'Excel',
            button: { title: 'Choose a workbook', to: '/workbooks/new' },
          },
        },
      ],
      api: ['/api/v1/workbooks', '/api/v1/workbook-editor'],
    },
  },
}

/** Where the built pages are, from the folder that this file is in. */
export const assets = '../src/phlo_stencil/observatory_assets'

const layout = {
  name: 'site_visit',
  description: 'What a nurse writes down at a visit',
  problem: null,
  loaded: true,
  workbook_count: 1,
}
const file = {
  name: 'Leeds.xlsx',
  byte_count: 9000,
  modified_at: '2026-12-01T09:00:00Z',
  problems: [],
  left_out: false,
}
const look = {
  filename: file.name,
  layout: layout.name,
  version: 'v1',
  reason: null,
  problems: [],
  sheets: [],
  tables: [
    {
      table: 'site_visit',
      columns: [
        { name: 'site', type: 'str' },
        { name: 'pulse', type: 'int' },
      ],
      rows: [['Leeds', 61]],
      row_count: 1,
    },
  ],
}

/** Stands in for the page that marks a workbook, and says that it is open. */
const editor = `<!doctype html><title>Editor</title><p>The sheet</p><script>
const say = (data) => parent.postMessage(data, location.origin)
addEventListener('message', ({ data }) => {
  if (data.type !== 'stencil:open') return
  document.querySelector('p').textContent = 'The sheet of ' + data.name
  say({ type: 'stencil:change', schema: data.schema, version: 'v1' })
  say({ type: 'stencil:state', canUndo: false, advanced: false, selected: null })
})
say({ type: 'stencil:ready' })
</script>`

/** What the API says for these pages, or null for another address. */
export function answer({ pathname }, env) {
  const path = pathname.replace('/api/v1/', '')
  const one = `workbooks/${layout.name}`
  return (
    {
      workbooks: { env, items: [layout] },
      [one]: {
        ...layout,
        env,
        text: 'name: site_visit',
        folder: 'inbox/site_visit',
        files: [file],
        tables: [{ table: 'site_visit', asset_id: 'files_site_visit' }],
        written: [],
      },
      'workbooks/look': look,
      [`${one}/files/${file.name}`]: look,
      [`${one}/files/${file.name}/content`]: 'A workbook',
      'workbook-editor/index.html': editor,
    }[path] ?? null
  )
}

/** From the Excel tab to one form, to the sheet that says where its values are, and to a new one. */
export async function tour({ browser, capture, base }) {
  const words = async () =>
    (await browser('eval', `document.querySelector('main').innerText`)).result
  await browser('open', `${base}/sources?env=staging`)
  // A click before the page's scripts run is lost. This button waits for them.
  await browser('wait', '[aria-label="Open a page beside this one"]:enabled')
  await browser('find', 'role', 'button', 'click', '--name', 'Excel')
  await browser('wait', '--text', 'What a nurse writes down')
  assert.match(await words(), /Choose a workbook/)
  await browser('find', 'role', 'link', 'click', '--name', layout.name)
  await browser('wait', 'table[aria-label="Rows for site_visit"]')
  assert.match(await words(), /1 workbook into 1 table[\s\S]*Leeds\.xlsx/)
  // It belongs to Sources in the menu, though it is not in the menu itself.
  await browser(
    'wait',
    '[data-check="menu"] a[href^="/sources"][aria-current="page"]',
  )
  await capture('01f4-page-of-a-package')
  await browser('open', `${base}/workbooks/${layout.name}/edit?env=staging`)
  await browser('wait', 'table[aria-label="What site_visit gets"]')
  await capture('01f5-layout')
  await browser('open', `${base}/workbooks/new?env=staging`)
  await browser('wait', '--text', 'Load a form that people fill in with Excel')
  await browser('open', `${base}/workbooks/gone?env=staging`)
  await browser('wait', '--text', 'There are no workbooks with that layout')
}
