/** The list of settings: what waits for what, what is saved where, and how it reads. */
import { describe, expect, it } from 'vitest'
import { emptySettings } from './data/api/settings'
import {
  asCommand,
  choose,
  forFile,
  isChosen,
  isOutOfReach,
  labelOf,
  matches,
  rowsOf,
  unsaved,
  waitsFor,
  whatRestarts,
  withDraft,
} from './settings-list'
import type { ProjectSetting } from './data/api/project-settings'
import type { Row } from './settings-list'

const setting = (
  name: string,
  more: Partial<ProjectSetting> = {},
): ProjectSetting => ({
  name,
  title: name,
  does: '',
  group: 'runs',
  value: false,
  default: false,
  choices: [
    { value: false, label: 'Off' },
    { value: true, label: 'On' },
  ],
  needs: null,
  only_when: null,
  ready: true,
  command: null,
  ...more,
})

const rows = rowsOf(
  [
    setting('wap.enabled', { value: true }),
    setting('wap.require_approval', { needs: 'wap.enabled', value: true }),
    setting('alerts.events.run_failed', {
      group: 'alerts',
      needs: 'alerts',
      ready: false,
      value: true,
      default: true,
    }),
    setting('trino.max', {
      value: '2h',
      default: null,
      choices: [
        { value: null, label: 'Never' },
        { value: '2h', label: '2 hours' },
      ],
    }),
  ],
  emptySettings,
  [{ name: 'phlo-extra', title: 'Extra' }],
)
const row = (id: string) => rows.find((one) => one.id === id) as Row

describe('the list of settings', () => {
  it('puts both kinds together by what they are about', () => {
    const alerts = rows.filter(({ group }) => group === 'alerts')
    expect(alerts.map(({ kept }) => kept)).toEqual(
      expect.arrayContaining(['file', 'app']),
    )
    expect(alerts[0].kept).toBe('file')
    expect(rows.at(-1)?.title).toBe('Extra')
  })

  it('leaves out merging where tables have no branches', () => {
    const ids = rowsOf([], emptySettings, [], { branches: false }).map(
      ({ id }) => id,
    )
    expect(ids).not.toContain('protectMain')
    expect(ids).toContain('signTags')
  })

  it('leaves out what no orchestrator would act on', () => {
    const ids = rowsOf([], emptySettings, [], { upkeep: false }).map(
      ({ id }) => id,
    )
    expect(ids).not.toContain('compactNightly')
    expect(ids).not.toContain('digest')
    expect(ids).toContain('protectMain')
  })

  it('knows what someone chose, and what is not saved', () => {
    expect(isChosen(row('wap.enabled'), {})).toBe(true)
    expect(isChosen(row('sla.gold'), {})).toBe(false)
    const draft = choose(rows, {}, row('sla.gold'), '60')
    expect(unsaved(rows, draft).map(({ id }) => id)).toEqual(['sla.gold'])
    expect(choose(rows, draft, row('sla.gold'), '')).toEqual({})
  })

  it('turns off what needs a setting that goes off', () => {
    const draft = choose(rows, {}, row('wap.enabled'), false)
    expect(draft).toEqual({
      'wap.enabled': false,
      'wap.require_approval': false,
    })
    expect(waitsFor(rows, row('wap.require_approval'), draft)?.title).toBe(
      'wap.enabled',
    )
    expect(waitsFor(rows, row('wap.require_approval'), {})).toBeNull()
    expect(waitsFor(rows, row('alerts.events.run_failed'), {})).toEqual({
      id: 'alerts',
      title: null,
    })
  })

  it('goes back to what phlo does by leaving the value out', () => {
    let draft = choose(rows, {}, row('trino.max'), null)
    expect(forFile(rows, draft)).toEqual(['trino.max='])
    draft = choose(rows, draft, row('trino.max'), { days: 90 })
    draft = choose(rows, draft, row('sla.gold'), '60')
    expect(forFile(rows, draft)).toEqual(['trino.max={"days":90}'])
    expect(asCommand(forFile(rows, draft))).toBe(
      `phlo settings set 'trino.max={"days":90}'`,
    )
    expect(asCommand(['a.b=true'])).toBe('phlo settings set a.b=true')
  })

  it('puts the draft in what this app keeps', () => {
    const extensions = [{ name: 'phlo-extra', title: 'Extra' }]
    const draft = {
      'sla.gold': '60',
      'features.metrics': false,
      'extensions.phlo-extra': false,
      'wap.enabled': false,
    }
    expect(withDraft(emptySettings, extensions, draft)).toEqual({
      ...emptySettings,
      sla: { ...emptySettings.sla, gold: '60' },
      features: { ...emptySettings.features, metrics: false },
      disabledExtensions: ['phlo-extra'],
    })
  })

  it('says a value as a person reads it', () => {
    expect(labelOf(row('trino.max'), '2h')).toBe('2 hours')
    expect(labelOf(row('sla.gold'), '60')).toBe('60 minutes')
    expect(labelOf(row('sla.gold'), '')).toBe('Never')
  })

  it('finds a setting by any of its words', () => {
    expect(matches(row('sla.gold'), 'late GOLD')).toBe(true)
    expect(matches(row('sla.gold'), 'silver')).toBe(false)
    expect(matches(row('sla.gold'), '')).toBe(true)
  })

  it('leaves what only the computer can turn on to the computer', () => {
    const terminal = (value: boolean) =>
      rowsOf(
        [setting('terminal.enabled', { value, command: 'phlo settings set' })],
        null,
        [],
      )[0]
    expect(isOutOfReach(terminal(false))).toBe(true)
    expect(isOutOfReach(terminal(true))).toBe(false)
    expect(isOutOfReach(row('sla.gold'))).toBe(false)
  })

  it('says what restarts', () => {
    const nothing = { starts: [], restarts: [], stops: [] }
    const files = [{ path: 'phlo.yaml', before: '', after: '' }]
    expect(whatRestarts({ ...nothing, files })).toEqual(['Nothing restarts.'])
    const said = whatRestarts({
      starts: ['trino-audit'],
      restarts: ['phlo-api', 'dagster'],
      stops: [],
      files,
    }).join(' ')
    expect(said).toContain('trino-audit starts.')
    expect(said).toContain('phlo-api and dagster restart.')
    expect(said).toContain('These pages can go away for a moment.')
  })

  it('lets someone type a setting without choices', () => {
    const [zone] = rowsOf(
      [setting('timezone', { value: 'UTC', default: 'UTC', choices: [] })],
      null,
      [],
    )
    expect(zone.choices).toBeNull()
    expect(labelOf(zone, 'UTC')).toBe('UTC')
    const draft = choose([zone], {}, zone, 'Europe/London')
    expect(forFile([zone], draft)).toEqual(['timezone="Europe/London"'])
  })
})
