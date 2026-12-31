/** Says in words how a tool stands, and what adding or removing it changes. */
import { are, counted, listed, number, sentence } from './words'
import type { Tone } from './data/types'
import type { Tool, ToolChange } from './data/api/tools'

export type Point = { key: string; words: string; more?: string; tone: Tone }

const groups: Array<{ key: Tool['group']; title: string }> = [
  { key: 'look', title: 'Look at data' },
  { key: 'bring_in', title: 'Bring data in' },
  { key: 'find', title: 'Find and describe data' },
  { key: 'share', title: 'Share data with programs' },
  { key: 'run', title: 'Run the lakehouse' },
]

export const grouped = (tools: Array<Tool>) =>
  groups
    .map((group) => ({
      ...group,
      rows: tools.filter((tool) => tool.group === group.key),
    }))
    .filter(({ rows }) => rows.length)

export const groupTitle = ({ group }: Tool) =>
  groups.find(({ key }) => key === group)?.title ?? group

export function state(tool: Tool): { words: string; tone: Tone } {
  if (tool.only_package && tool.added) return { words: 'Added', tone: 'ok' }
  if (tool.failing) return { words: 'Failing', tone: 'bad' }
  if (tool.running) return { words: 'Running', tone: 'ok' }
  if (tool.added) return { words: 'Not running', tone: 'warn' }
  if (tool.no_use) return { words: 'Doesn’t work here', tone: 'neutral' }
  return { words: 'Not added', tone: 'neutral' }
}

/** One that is no use here can still be taken out, unless another package brought it. */
export const canChange = ({
  added,
  no_use: noUse,
  comes_along: comesAlong,
}: Tool) => (added ? !comesAlong : !noUse)

/** How many are in, can be added, and cannot work here: "2 added, 14 more you can add". */
export function tally(tools: Array<Tool>) {
  const added = tools.filter((tool) => tool.added).length
  const more = tools.filter((tool) => !tool.added && canChange(tool)).length
  const not = tools.length - added - more
  return [
    `${number(added)} added`,
    `${number(more)} more you can add`,
    ...(not
      ? [`${number(not)} that ${are(not, 'doesn’t', 'don’t')} work here`]
      : []),
  ].join(', ')
}

/** Where a tool would work that is no use here: "Move it to a pond or a lake". */
export const wayTo = ({ works_on: stacks }: Tool) =>
  `Move it to ${stacks.map((stack) => `a ${stack}`).join(' or ')}`

/** What phlo promises about a tool, when that is less than usual. */
export const caution = ({ support }: Tool) =>
  support === 'preview'
    ? {
        label: 'Preview',
        words: 'phlo’s support for it is new, and it can still change.',
      }
    : support === 'development_only'
      ? {
          label: 'For trying out',
          words:
            'phlo does not support it for a lakehouse that people rely on.',
        }
      : null

const names = (parts: ToolChange['starts']) => parts.map(({ name }) => name)

/** The parts that these pages come from. */
const pages = new Set(['phlo-api', 'observatory'])

function restarts({ restarts: parts }: ToolChange): Array<Point> {
  if (!parts.length) return []
  const own = parts.some(({ name }) => pages.has(name))
  const others = parts.some(({ name }) => !pages.has(name))
  return [
    {
      key: 'restarts',
      words: `${listed(names(parts))} ${are(parts.length, 'starts', 'start')} again`,
      more: [
        ...(own ? ['These pages come back by themselves.'] : []),
        ...(others ? ['A run that is going on then can be cut off.'] : []),
      ].join(' '),
      tone: 'warn',
    },
  ]
}

function passwords({ passwords: made }: ToolChange): Array<Point> {
  return made.length
    ? [
        {
          key: 'passwords',
          words: `${counted(made.length, 'new password')}`,
          more: 'Made for you, and kept with the others.',
          tone: 'ok',
        },
      ]
    : []
}

const container = (tool: Tool): Array<Point> =>
  tool.in_container && !tool.added
    ? [
        {
          key: 'container',
          words: 'It runs in a container',
          more: 'This needs Docker or Podman. The rest of the lakehouse still runs without them.',
          tone: 'ok',
        },
      ]
    : []


/** One point for each new package, or one for all when many come along. */
function newPackages(packages: Array<string>): Array<Point> {
  if (!packages.length) return []
  const one = packages.length === 1
  return [
    {
      key: 'packages',
      words: one
        ? `The project gets the package ${packages[0]}`
        : `The project gets ${counted(packages.length, 'package')}`,
      more: one
        ? 'So everyone who uses this project gets it too.'
        : `${packages.join(', ')}. Everyone who uses this project gets them too.`,
      tone: 'ok',
    },
  ]
}

const movedPackages = ({ moves_packages: moved }: ToolChange): Array<Point> =>
  moved.length
    ? [
        {
          key: 'moves',
          words: `${counted(moved.length, 'package')} ${are(moved.length, 'changes', 'change')} version`,
          more: `${moved.join(', ')}.`,
          tone: 'warn',
        },
      ]
    : []

/** What a change does, apart from phlo.yaml, which has its lines shown. */
export const points = (tool: Tool, change: ToolChange): Array<Point> => [
  ...container(tool),
  ...installPoints(change),
]

/** The same, for whoever does not know the tool, or when there is none. */
export function installPoints(change: ToolChange): Array<Point> {
  return [
    ...change.removes_packages.map((name) => ({
      key: `removes ${name}`,
      words: `The project no longer has the package ${name}`,
      more: 'Pipelines that use it stop working.',
      tone: 'bad' as const,
    })),
    ...newPackages(change.packages),
    ...movedPackages(change),
    ...change.starts.map(({ name, description }) => ({
      key: `starts ${name}`,
      words: `A new service: ${name}`,
      more: description,
      tone: 'ok' as const,
    })),
    ...change.stops.map(({ name, description }) => ({
      key: `stops ${name}`,
      words: `${sentence(name)} stops`,
      more: description,
      tone: 'bad' as const,
    })),
    ...restarts(change),
    ...passwords(change),
  ]
}

/** Why the change cannot be made now, or null. */
export const obstacle = ({
  taken_ports: taken,
  no_containers: noContainers,
}: ToolChange) =>
  noContainers
    ? `This needs Docker or Podman on the lakehouse’s computer. ${noContainers}`
    : taken.length
      ? taken
          .map(
            ({ service, port }) =>
              `${service} needs port ${port} of the lakehouse’s computer, and another program there uses it.`,
          )
          .join(' ')
      : null
