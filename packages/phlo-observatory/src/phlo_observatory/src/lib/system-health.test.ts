/** Checks what the System health page, Home and the menu say about memory, processor and disk. */
import { describe, expect, it } from 'vitest'
import { linesOf, percent, runningShort } from './system-health'
import type { HostHealth } from './data/api/host'
import type { Machine } from './system-health'

const GB = 1024 ** 3
const machine = (more: Partial<Machine> = {}): Machine => ({
  id: 'computer',
  mark: 'ok',
  cores: 8,
  memory: { total_bytes: 16 * GB, used_bytes: 6 * GB, mark: 'ok' },
  processor: { percent: 25, mark: 'ok' },
  disks: [{ id: 'project', total_bytes: 500e9, free_bytes: 200e9, mark: 'ok' }],
  history: [],
  ...more,
})
const health = (...machines: Array<Machine>): HostHealth => ({
  seen_at: '2026-12-25T09:00:00Z',
  mark: 'ok',
  machines,
})

describe('the lines of a machine', () => {
  it('say how much is in use and what is left', () => {
    expect(
      linesOf(machine()).map(({ id, says, share }) => [
        id,
        says,
        percent(share),
      ]),
    ).toEqual([
      ['computer.memory', '6.0 of 16 GB in use', '37%'],
      ['computer.processor', 'About 2.0 of 8 cores at work', '25%'],
      ['computer.disk.project', '200 GB free of 500 GB', '60%'],
    ])
  })

  it('say that something is not known, and never make it up', () => {
    const lines = linesOf(
      machine({
        id: 'containers',
        cores: 4,
        memory: { total_bytes: 6 * GB, used_bytes: null, mark: 'unknown' },
        processor: { percent: null, mark: 'unknown' },
        disks: [
          {
            id: 'containers',
            total_bytes: null,
            free_bytes: null,
            mark: 'unknown',
          },
        ],
      }),
    )
    expect(lines.map(({ says }) => says)).toEqual([
      '6.0 GB in all. How much is in use is not known',
      'Not known',
      'Not known',
    ])
    expect(lines.every(({ share, mark }) => !share && mark === 'none')).toBe(
      true,
    )
  })

  it('tell two disks of one computer apart', () => {
    const disks: Machine['disks'] = [
      ...machine().disks,
      { id: 'containers', total_bytes: 60e9, free_bytes: 30e9, mark: 'ok' },
    ]
    expect(linesOf(machine({ disks })).map(({ title }) => title)).toEqual([
      'Memory',
      'Processor',
      'Disk',
      'Disk of the containers',
    ])
  })
})

describe('what runs short', () => {
  it('has the worst first, also on the machine of the containers', () => {
    const inside = machine({
      id: 'containers',
      memory: { total_bytes: 8 * GB, used_bytes: 7.5 * GB, mark: 'warn' },
      disks: [
        { id: 'containers', total_bytes: 60e9, free_bytes: 1e9, mark: 'bad' },
      ],
    })
    expect(runningShort(health(machine(), inside))).toEqual([
      {
        id: 'containers.disk.containers',
        mark: 'bad',
        title: 'The disk of the containers is nearly full',
        says: '1 GB is free of 60 GB',
      },
      {
        id: 'containers.memory',
        mark: 'warn',
        title: 'Little memory is left on the containers’ machine',
        says: '0.5 of 8 GB is free',
      },
    ])
  })

  it('leaves out a busy processor and what is not known', () => {
    const busy = machine({
      memory: { total_bytes: null, used_bytes: null, mark: 'unknown' },
      processor: { percent: 99, mark: 'warn' },
    })
    expect(runningShort(health(busy))).toEqual([])
    expect(linesOf(busy)[1]?.says).toBe(
      'At work without a break for half an hour',
    )
  })
})
