/** Checks which shown commands run, as what, and which of them ask first. */
import { expect, test } from 'vitest'
import { commandsIn, knownCommand } from './commands'

test.each([
  ['phlo logs --run 4e09d3ba', 'runs.log', { run: '4e09d3ba' }],
  ['phlo logs --run 4e09d3ba --diff', 'runs.diff', { run: '4e09d3ba' }],
  ['phlo logs --run 4e09d3ba --verbose', 'runs.debug', { run: '4e09d3ba' }],
  ['phlo try inspect orders-1', 'tries.show', { name: 'orders-1' }],
  [
    'phlo run shop/orders --partition 2025-03-10',
    'runs.again',
    { asset: 'shop/orders', partition: '2025-03-10' },
  ],
  ['phlo why shop/orders', 'runs.why', { subject: 'shop/orders' }],
  ['phlo change show orders-1', 'changes.show', { change: 'orders-1' }],
  ['phlo try run daily_revenue', 'models.try', { model: 'daily_revenue' }],
  [
    'phlo exports deliver daily_file',
    'exports.deliver',
    { asset: 'daily_file' },
  ],
  ['phlo secrets use --help', 'secrets.vaults', {}],
  ['phlo services ports', 'services.ports', {}],
  ['phlo packages search vault', 'packages.search', { word: 'vault' }],
  [
    'phlo services upgrade --auth --output upgrade-plan.json',
    'sign_in.plan',
    {},
  ],
  [
    `phlo services upgrade --auth --apply upgrade-plan.json --confirm ${'a'.repeat(64)}`,
    'sign_in.apply',
    { token: 'a'.repeat(64) },
  ],
  ['phlo services add notebooks', 'tools.add', { name: 'notebooks' }],
  ['phlo services start', 'services.start', {}],
  [
    'phlo storage clear leftover:superset-home',
    'storage.clear',
    { place: 'leftover:superset-home' },
  ],
])('%s runs', (command, kind, details) => {
  expect(knownCommand(command)).toMatchObject({ kind, details })
})

test.each([
  'phlo why',
  'phlo why --json',
  'phlo why orders; rm -rf /',
  'phlo why orders && phlo stop',
  'phlo secrets export',
  'phlo settings set wap.enabled=true',
  'rm -rf /',
])('%s does not', (command) => {
  expect(knownCommand(command)).toBeNull()
})

test.each([
  ['phlo secrets get API_TOKEN', 'secrets.show', { name: 'API_TOKEN' }],
  [
    'phlo connect powerbi --show-secrets',
    'connect.show',
    { client: 'powerbi' },
  ],
  ['phlo settings set terminal.enabled=true', 'terminal.on', {}],
])('%s runs only at the lakehouse’s own computer', (command, kind, details) => {
  expect(knownCommand(command)).toMatchObject({ kind, details, onlyHere: true })
})

test('only what deletes or sends something asks first', () => {
  expect(knownCommand('phlo why orders')?.first).toBeUndefined()
  expect(knownCommand('phlo exports deliver a')?.first).toHaveLength(1)
  expect(
    knownCommand('phlo storage clear computer:images')?.first?.[0],
  ).toMatch(/no project/)
  expect(knownCommand('phlo storage clear leftover:x')?.first?.[0]).toMatch(
    /removed tool/,
  )
})

test('commands are found in what a command says, each once and in order', () => {
  const said = [
    'Run `phlo why shop/orders` to see why.',
    'The whole story: phlo logs --run 4e09d3ba.',
    'Again: phlo why shop/orders, or uv run phlo storage show',
  ].join('\n')
  expect(commandsIn(said)).toEqual([
    'phlo why shop/orders',
    'phlo logs --run 4e09d3ba',
  ])
  expect(commandsIn('Nothing to run.')).toEqual([])
})
