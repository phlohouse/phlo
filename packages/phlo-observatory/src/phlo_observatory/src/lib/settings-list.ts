/** Everything someone can choose, as one list: what phlo.yaml holds, and what this app keeps. */
import { emptySettings } from '@/lib/data/api/settings'
import { groups } from '@/lib/data/api/project-settings'
import { counted, listed } from '@/lib/words'
import type {
  ProjectSetting,
  SettingGroup,
  SettingsChange,
} from '@/lib/data/api/project-settings'
import type { Settings, WorkspaceFeatures } from '@/lib/data/api/settings'

export type Value = ProjectSetting['value']

export type Row = {
  id: string
  group: SettingGroup
  title: string
  does: string
  value: Value
  /** What it is until someone chooses. */
  start: Value
  /** What to pick from. Without them, someone types it. */
  choices: Array<{ value: Value; label: string }> | null
  unit?: string
  placeholder?: string
  /** The setting that has to be on first, and whether it is. */
  needs: { id: string; on: boolean } | null
  /** It shows only while another setting has one of these values. */
  onlyWhen: { id: string; values: Array<Value> } | null
  /** What turns it on at the lakehouse's computer, where no page may. */
  command: string | null
  /** Where it is kept: in phlo.yaml, or by this app. */
  kept: 'file' | 'app'
}

/** What someone changed and did not save, by the id of its row. */
export type Draft = Record<string, Value>

export const groupTitles: Record<SettingGroup, string> = {
  assistant: 'Ask phlo and drafts',
  runs: 'Running pipelines',
  tables: 'Fresh and tidy tables',
  changes: 'Changes to models and tables',
  alerts: 'Alerts',
  ask: 'Questions and notebooks',
  machine: 'This computer',
  security: 'Security',
  pages: 'Pages in the menu',
}

export const same = (one: Value, other: Value) =>
  JSON.stringify(one) === JSON.stringify(other)

type AppSetting = {
  id: string
  group: SettingGroup
  title: string
  does?: string
  unit?: string
  placeholder?: string
  read: (settings: Settings) => string | boolean
  write: (settings: Settings, value: Value) => Settings
}

const plain = (
  group: SettingGroup,
  id: Exclude<keyof Settings, 'sla' | 'features' | 'disabledExtensions'>,
  title: string,
  more: Pick<AppSetting, 'does' | 'unit' | 'placeholder'> = {},
): AppSetting => ({
  id,
  group,
  title,
  ...more,
  read: (settings) => settings[id],
  write: (settings, value) => ({ ...settings, [id]: value }),
})

const fresh = (layer: keyof Settings['sla']): AppSetting => ({
  id: `sla.${layer}`,
  group: 'tables',
  title: `A ${layer} table is late after`,
  does: 'For tables that do not say so themselves.',
  unit: 'minutes',
  placeholder: 'Never',
  read: ({ sla }) => sla[layer],
  write: (settings, value) => ({
    ...settings,
    sla: { ...settings.sla, [layer]: value },
  }),
})

const page = (
  key: keyof WorkspaceFeatures,
  title: string,
  does: string,
): AppSetting => ({
  id: `features.${key}`,
  group: 'pages',
  title,
  does,
  read: ({ features }) => features[key],
  write: (settings, value) => ({
    ...settings,
    features: { ...settings.features, [key]: value },
  }),
})

/** A page that a package brings. */
export type Extension = { name: string; title: string }

const extension = ({ name, title }: Extension): AppSetting => ({
  id: `extensions.${name}`,
  group: 'pages',
  title,
  does: `From the package ${name}.`,
  read: ({ disabledExtensions }) => !disabledExtensions.includes(name),
  write: (settings, value) => {
    const others = settings.disabledExtensions.filter((one) => one !== name)
    return {
      ...settings,
      disabledExtensions: value ? others : [...others, name],
    }
  },
})

const app: Array<AppSetting> = [
  fresh('bronze'),
  fresh('silver'),
  fresh('gold'),
  plain('tables', 'openIncidentOnBreach', 'Open an incident for a late table'),
  plain('tables', 'holdDownstream', 'Wait for a late table', {
    does: 'Runs that read it do not start until it is fresh again.',
  }),
  plain('tables', 'compactNightly', 'Join small files every night', {
    does: 'At 02:00, for tables with 200 small files or more. They read faster then.',
  }),
  plain('tables', 'fileSize', 'Join them into files of', {
    unit: 'MB',
    placeholder: '256',
  }),
  plain('tables', 'expireDays', 'Forget old versions of a table after', {
    does: 'phlo plans it, and a person confirms the plan.',
    unit: 'days',
    placeholder: 'Never',
  }),
  plain('tables', 'keepTagged', 'Keep versions that have a release tag'),
  plain('tables', 'orphan', 'Look for files no table uses', {
    does: 'Such as Sundays 03:00.',
    placeholder: 'Never',
  }),
  plain('changes', 'protectMain', 'Nobody writes straight to main'),
  plain('changes', 'requireReason', 'Ask why when a branch goes into main'),
  plain('changes', 'secondReviewer', 'A second person approves gold tables', {
    does: 'Before a branch that changes one goes into main.',
  }),
  plain('changes', 'signTags', 'Sign release tags'),
  plain('alerts', 'chat', 'Chat channel', { placeholder: '#data-platform' }),
  plain('alerts', 'digest', 'Send a summary by email', {
    does: 'Such as Daily at 08:00.',
    placeholder: 'Never',
  }),
  plain('alerts', 'notifyOwners', 'Tell the owner of a table that fails'),
  plain('alerts', 'notifyConsumers', 'Tell those who use a late table'),
  plain('security', 'retention', 'Keep the audit log for', {
    unit: 'years',
    placeholder: 'Always',
  }),
  page('query', 'Query', 'Ask questions in SQL.'),
  page('notebooks', 'Notebooks', 'SQL and Python in one document.'),
  page('transform', 'Models', 'Change the SQL behind a table.'),
  page('metrics', 'Metrics', 'Numbers with one agreed meaning.'),
  page(
    'reports',
    'Reports',
    'Pages with text, charts and tables, for people you choose.',
  ),
  page('dataProducts', 'Data products', 'Tables that belong together.'),
]

const aboutBranches = new Set([
  'protectMain',
  'requireReason',
  'secondReviewer',
])

/** What the orchestrator does all the time, where it does. */
const aboutUpkeep = new Set([
  'openIncidentOnBreach',
  'holdDownstream',
  'compactNightly',
  'fileSize',
  'expireDays',
  'keepTagged',
  'orphan',
  'digest',
])

const kept = (extensions: Array<Extension>) => [
  ...app,
  ...extensions.map(extension),
]

const onOff = [
  { value: false, label: 'Off' },
  { value: true, label: 'On' },
]

/** In the order of the groups, with those of phlo.yaml first in each. */
export function rowsOf(
  project: Array<ProjectSetting>,
  settings: Settings | null,
  extensions: Array<Extension>,
  { branches = true, upkeep = true } = {},
): Array<Row> {
  const rows = project.map(
    ({
      name,
      default: start,
      needs,
      ready,
      choices,
      only_when: only,
      ...setting
    }): Row => ({
      ...setting,
      choices: choices.length ? choices : null,
      id: name,
      start,
      needs: needs ? { id: needs, on: ready } : null,
      onlyWhen: only ? { id: only.name, values: only.values } : null,
      kept: 'file',
    }),
  )
  if (settings)
    for (const { read, write: _write, does = '', ...setting } of kept(
      extensions,
    )) {
      const value = read(settings)
      rows.push({
        ...setting,
        does,
        value,
        start: read(emptySettings),
        choices: typeof value === 'boolean' ? onOff : null,
        needs: null,
        onlyWhen: null,
        command: null,
        kept: 'app',
      })
    }
  const shown = rows.filter(
    ({ id }) =>
      (branches || !aboutBranches.has(id)) && (upkeep || !aboutUpkeep.has(id)),
  )
  return groups.flatMap((group) => shown.filter((row) => row.group === group))
}

export const valueOf = (row: Row, draft: Draft): Value =>
  row.id in draft ? draft[row.id] : row.value

/** Someone chose something else than what phlo does by itself. */
export const isChosen = (row: Row, draft: Draft) =>
  !same(valueOf(row, draft), row.start)

/** Whether it means something with what is chosen now. */
export function applies(rows: Array<Row>, row: Row, draft: Draft) {
  const { onlyWhen } = row
  if (!onlyWhen) return true
  const other = rows.find((one) => one.id === onlyWhen.id)
  return (
    !other ||
    onlyWhen.values.some((value) => same(value, valueOf(other, draft)))
  )
}

/** What this one waits for, or null when it can be chosen now. */
export function waitsFor(rows: Array<Row>, row: Row, draft: Draft) {
  if (!row.needs) return null
  const { id, on } = row.needs
  const other = rows.find((one) => one.id === id)
  const isOn = other ? Boolean(valueOf(other, draft)) : on
  return isOn ? null : { id, title: other?.title ?? null }
}

/** Whether only someone at the lakehouse's computer can change it now. A page can turn it off. */
export const isOutOfReach = (row: Row) =>
  row.command !== null && same(row.value, row.start)

/** The draft with one more choice. What needs a setting that goes off goes off with it. */
export function choose(
  rows: Array<Row>,
  draft: Draft,
  row: Row,
  value: Value,
): Draft {
  let next = { ...draft }
  if (same(value, row.value)) delete next[row.id]
  else next[row.id] = value
  for (const other of rows)
    if (!value && other.needs?.id === row.id && isChosen(other, next))
      next = choose(rows, next, other, other.start)
  return next
}

/** The rows with something to save. One that was saved elsewhere meanwhile is not. */
export const unsaved = (rows: Array<Row>, draft: Draft) =>
  rows.filter((row) => !same(valueOf(row, draft), row.value))

/** As `phlo settings set` takes them. Without a value it goes back to what phlo does. */
export const forFile = (rows: Array<Row>, draft: Draft) =>
  unsaved(rows, draft)
    .filter((row) => row.kept === 'file')
    .map(
      (row) =>
        `${row.id}=${isChosen(row, draft) ? JSON.stringify(valueOf(row, draft)) : ''}`,
    )

/** The app's own settings with the draft in them. */
export const withDraft = (
  settings: Settings,
  extensions: Array<Extension>,
  draft: Draft,
) =>
  kept(extensions)
    .filter(({ id }) => id in draft)
    .reduce((all, { id, write }) => write(all, draft[id]), settings)

/** As someone types it in a terminal. */
export const asCommand = (changes: Array<string>) =>
  [
    'phlo settings set',
    ...changes.map((one) =>
      /^[\w.=-]+$/.test(one) ? one : `'${one.replaceAll("'", `'\\''`)}'`,
    ),
  ].join(' ')

export function labelOf(row: Row, value: Value) {
  const choice = row.choices?.find((one) => same(one.value, value))
  if (choice) return choice.label
  if (value === '' || value === null) return row.placeholder ?? 'Not set'
  const text = typeof value === 'string' ? value : JSON.stringify(value)
  return row.unit ? `${text} ${row.unit}` : text
}

export const matches = (row: Row, words: string) => {
  const text = `${row.title} ${row.does} ${row.id} ${groupTitles[row.group]}`
  return words
    .toLowerCase()
    .split(/\s+/)
    .every((word) => text.toLowerCase().includes(word))
}

/** What happens to the services, a sentence for each thing. */
export function whatRestarts({ starts, restarts, stops }: SettingsChange) {
  if (!starts.length && !restarts.length && !stops.length)
    return ['Nothing restarts.']
  const verb = (names: Array<string>, one: string) =>
    `${listed(names, Math.max(names.length, 1))} ${names.length === 1 ? `${one}s` : one}.`
  return [
    ...(starts.length ? [verb(starts, 'start')] : []),
    ...(restarts.length
      ? [
          verb(restarts, 'restart'),
          'A run that is using one of them can fail. Run it again afterwards.',
          'If one does not start with the new settings, phlo puts the old ones back.',
        ]
      : []),
    ...(restarts.some((name) => /observatory|phlo-api/.test(name))
      ? ['These pages can go away for a moment.']
      : []),
    ...(stops.length ? [verb(stops, 'stop')] : []),
  ]
}

export const countUnsaved = (count: number) =>
  `${counted(count, 'change')} ${count === 1 ? 'is' : 'are'} not saved`
