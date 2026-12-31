/** What the Tools pages say about a tool and about what adding or removing it changes. */
import { describe, expect, it } from 'vitest'
import {
  canChange,
  caution,
  grouped,
  obstacle,
  points,
  state,
  tally,
  wayTo,
} from './tools'
import type { Tool, ToolChange } from './data/api/tools'

const tool = (more: Partial<Tool> = {}): Tool => ({
  name: 'superset',
  service: 'superset',
  title: 'Superset',
  does: 'Make charts.',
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
const change = (more: Partial<ToolChange> = {}): ToolChange => ({
  starts: [],
  stops: [],
  restarts: [],
  packages: [],
  removes_packages: [],
  moves_packages: [],
  passwords: [],
  needs: [],
  taken_ports: [],
  no_containers: null,
  settings: [],
  complete: true,
  ...more,
})
const part = (name: string) => ({ name, description: `What ${name} does` })
const words = (more: Partial<ToolChange>) =>
  points(tool(), change(more)).map((point) => point.words)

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

describe('a tool that is only a package', () => {
  const fivetran = { only_package: true, added: true, running: true }

  it('is added, and never running or down', () => {
    expect(state(tool(fivetran)).words).toBe('Added')
    expect(state(tool({ only_package: true })).words).toBe('Not added')
  })

  it('stays when another package brought it', () => {
    expect(canChange(tool(fivetran))).toBe(true)
    expect(canChange(tool({ ...fivetran, comes_along: true }))).toBe(false)
  })

  it('says that pipelines lose it', () => {
    const [point] = points(
      tool(fivetran),
      change({ removes_packages: ['phlo-fivetran'] }),
    )
    expect(point.words).toContain('no longer has the package phlo-fivetran')
    expect(point.more).toContain('Pipelines')
  })
})

describe('how many tools there are', () => {
  it('does not offer those that cannot work here', () => {
    const noUse = tool({ no_use: 'It asks Trino.' })
    expect(tally([tool({ added: true }), tool(), noUse, noUse])).toBe(
      '1 added, 1 more you can add, 2 that don’t work here',
    )
    expect(tally([tool()])).toBe('0 added, 1 more you can add')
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
    expect(points(tool(), change())).toEqual([])
  })

  it('says who notices that a service starts again', () => {
    const more = (names: Array<string>) =>
      points(tool(), change({ restarts: names.map(part) }))[0].more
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
      obstacle(change({ taken_ports: [{ service: 'phlo-api', port: 8088 }] })),
    ).toMatch(/^phlo-api needs port 8088/)
  })
})

describe('a tool in a lakehouse without containers', () => {
  it('says that it needs Docker, and that the rest does not', () => {
    const [point] = points(tool({ in_container: true }), change())
    expect(point.words).toBe('It runs in a container')
    expect(point.more).toContain('Docker or Podman')
    expect(points(tool({ in_container: true, added: true }), change())).toEqual(
      [],
    )
  })

  it('cannot be added while this computer has no Docker', () => {
    expect(obstacle(change({ no_containers: 'Docker is not running.' }))).toBe(
      'This needs Docker or Podman on the lakehouse’s computer. Docker is not running.',
    )
  })

  it('cannot be added when it is no use here, and can still be removed', () => {
    const noUse = 'It asks Trino.'
    expect(canChange(tool({ no_use: noUse }))).toBe(false)
    expect(state(tool({ no_use: noUse })).words).toBe('Doesn’t work here')
    expect(canChange(tool({ no_use: noUse, added: true }))).toBe(true)
    expect(wayTo(tool({ works_on: ['pond', 'lake'] }))).toBe(
      'Move it to a pond or a lake',
    )
    expect(canChange(tool({ in_container: true }))).toBe(true)
  })
})

describe('what installing packages changes', () => {
  it('names one, and counts more', () => {
    expect(words({ packages: ['lxml 6.0'] })).toEqual([
      'The project gets the package lxml 6.0',
    ])
    const [all] = points(tool(), change({ packages: ['a', 'b', 'c', 'd'] }))
    expect(all).toMatchObject({
      words: 'The project gets 4 packages',
      more: 'a, b, c, d. Everyone who uses this project gets them too.',
    })
  })

  it('warns of the versions that change', () => {
    expect(words({ moves_packages: ['pandas 2.1 to 2.3'] })).toEqual([
      '1 package changes version',
    ])
  })
})
