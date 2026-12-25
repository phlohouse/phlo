/** Says how full the lakehouse's computer is, and the machine of its containers when that is another. */
import { size } from './table-facts'
import { memory } from './words'
import type { MarkTone } from '@/components/ui/marks'
import type { HostHealth } from './data/api/host'

export type Machine = HostHealth['machines'][number]
type Mark = HostHealth['mark']
type Part = 'memory' | 'processor' | 'disk'

const tones: Record<Mark, MarkTone> = {
  ok: 'ok',
  warn: 'warn',
  bad: 'bad',
  unknown: 'none',
}

export const machineNames: Record<Machine['id'], string> = {
  computer: 'The lakehouse’s computer',
  containers: 'The containers’ machine',
}
const where: Record<Machine['id'], string> = {
  computer: 'the lakehouse’s computer',
  containers: 'the containers’ machine',
}

/** One line of the page: memory, the processor or a disk of a machine. */
export type HealthLine = {
  /** Such as containers.memory, for the address of the page. */
  id: string
  part: Part
  machine: Machine
  disk: Machine['disks'][number] | null
  title: string
  mark: MarkTone
  /** How much of it is in use, from 0 to 1. Null when nobody can tell. */
  share: number | null
  /** "9.9 of 16 GB in use" */
  says: string
}

export const notKnown = 'Not known'

/** Rounded down, so that it says 100% only when nothing is left. */
export const percent = (share: number | null) =>
  share === null ? notKnown : `${Math.floor(share * 100)}%`

const shareOf = (used: number | null, total: number | null) =>
  used !== null && total ? used / total : null

function memoryLine(machine: Machine): HealthLine {
  const { used_bytes: used, total_bytes: total, mark } = machine.memory
  return {
    id: `${machine.id}.memory`,
    part: 'memory',
    machine,
    disk: null,
    title: 'Memory',
    mark: tones[mark],
    share: shareOf(used, total),
    says:
      total === null
        ? notKnown
        : used === null
          ? `${memory(total, null)} in all. How much is in use is not known`
          : `${memory(used, total)} in use`,
  }
}

function processorLine(machine: Machine): HealthLine {
  const { percent: busy, mark } = machine.processor
  const cores = machine.cores === null ? '' : ` of ${machine.cores} cores`
  return {
    id: `${machine.id}.processor`,
    part: 'processor',
    machine,
    disk: null,
    title: 'Processor',
    mark: tones[mark],
    share: busy === null ? null : busy / 100,
    says:
      busy === null
        ? notKnown
        : mark === 'warn'
          ? 'At work without a break for half an hour'
          : machine.cores === null
            ? 'Of all cores together'
            : `About ${((busy / 100) * machine.cores).toFixed(1)}${cores} at work`,
  }
}

function diskLine(
  machine: Machine,
  disk: Machine['disks'][number],
): HealthLine {
  const { total_bytes: total, free_bytes: free, mark } = disk
  return {
    id: `${machine.id}.disk.${disk.id}`,
    part: 'disk',
    machine,
    disk,
    title:
      machine.disks.length > 1 && disk.id === 'containers'
        ? 'Disk of the containers'
        : 'Disk',
    mark: tones[mark],
    share: total && free !== null ? 1 - free / total : null,
    says:
      free === null || total === null
        ? notKnown
        : `${size(free)} free of ${size(total)}`,
  }
}

export const linesOf = (machine: Machine): Array<HealthLine> => [
  memoryLine(machine),
  processorLine(machine),
  ...machine.disks.map((disk) => diskLine(machine, disk)),
]

export type Short = {
  /** The line on the page of its own, for a link to it. */
  id: string
  mark: 'warn' | 'bad'
  /** "Little memory is left on the containers’ machine" */
  title: string
  /** "0.5 of 8 GB is free" */
  says: string
}

function shortWords({ part, machine, disk }: HealthLine) {
  if (part === 'memory') {
    const { used_bytes: used, total_bytes: total } = machine.memory
    return {
      title: `Little memory is left on ${where[machine.id]}`,
      says: `${memory((total ?? 0) - (used ?? 0), total)} is free`,
    }
  }
  return {
    title:
      disk?.id === 'containers'
        ? 'The disk of the containers is nearly full'
        : 'The disk of the lakehouse’s computer is nearly full',
    says: `${size(disk?.free_bytes ?? 0)} is free of ${size(disk?.total_bytes ?? 0)}`,
  }
}

/** The memory and disks that need someone before they run out, the worst first. */
export function runningShort({ machines }: HostHealth): Array<Short> {
  const lines = machines.flatMap(linesOf)
  return (['bad', 'warn'] as const).flatMap((mark) =>
    lines
      // A busy processor makes things slower. It does not run out.
      .filter((line) => line.mark === mark && line.part !== 'processor')
      .map((line) => ({ id: line.id, mark, ...shortWords(line) })),
  )
}
