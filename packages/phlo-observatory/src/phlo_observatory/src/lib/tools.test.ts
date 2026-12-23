/** What the Tools pages say about a tool and about what adding or removing it changes. */
import { describe, expect, it } from 'vitest'
import { caution, grouped, obstacle, points, state } from './tools'
import type { Tool, ToolChange } from './data/api/tools'

const tool = (more: Partial<Tool> = {}): Tool => ({
  name: 'superset',
  service: 'superset',
  title: 'Superset',
  does: 'Make charts.',
  group: 'look',
  keeps: null,
  added: false,
  running: false,
  failing: false,
  installed: true,
  needs_containers: false,
  support: 'supported_core',
  port: null,
  page: null,
  ...more,
})
const change = (more: Partial<ToolChange> = {}): ToolChange => ({
  starts: [],
  stops: [],
  restarts: [],
  packages: [],
  passwords: [],
  needs: [],
  taken_ports: [],
  settings: null,
  complete: true,
  ...more,
})
const part = (name: string) => ({ name, description: `What ${name} does` })
const words = (more: Partial<ToolChange>) =>
  points(change(more)).map((point) => point.words)

describe('how a tool stands', () => {
  it('does not call one that keeps stopping a running one', () => {
    const added = { added: true, running: true }
    expect(state(tool({ ...added, failing: true })).words).toBe('Failing')
    expect(state(tool(added)).words).toBe('Running')
    expect(state(tool({ added: true })).words).toBe('Not running')
    expect(state(tool()).words).toBe('Not added')
  })

  it('warns only about what phlo does not fully support', () => {
    expect(caution(tool())).toBeNull()
    expect(caution(tool({ support: null }))).toBeNull()
    expect(caution(tool({ support: 'preview' }))?.label).toBe('Preview')
    expect(caution(tool({ support: 'development_only' }))?.label).toBe(
      'For trying out',
    )
  })

  it('leaves out groups without a tool', () => {
    const rows = grouped([tool({ group: 'run' }), tool({ group: 'look' })])
    expect(rows.map(({ key }) => key)).toEqual(['look', 'run'])
  })
})

describe('what a change does', () => {
  it('names each part of it', () => {
    expect(
      words({
        packages: ['phlo-superset'],
        starts: [part('superset')],
        stops: [part('hasura')],
        passwords: ['A', 'B'],
      }),
    ).toEqual([
      'The project gets the package phlo-superset',
      'A new service: superset',
      'Hasura stops',
      '2 new passwords',
    ])
    expect(points(change())).toEqual([])
  })

  it('says who notices that a service starts again', () => {
    const more = (names: Array<string>) =>
      points(change({ restarts: names.map(part) }))[0].more
    expect(more(['phlo-api'])).toBe('These pages come back by themselves.')
    expect(more(['dagster'])).toBe(
      'A run that is going on then can be cut off.',
    )
    expect(more(['dagster', 'observatory'])).toContain('These pages')
    expect(words({ restarts: [part('dagster')] })).toEqual([
      'dagster starts again',
    ])
  })

  it('names the port that another program uses', () => {
    expect(obstacle(change())).toBeNull()
    expect(
      obstacle(change({ taken_ports: [{ service: 'superset', port: 8088 }] })),
    ).toContain('Superset needs port 8088')
  })
})
