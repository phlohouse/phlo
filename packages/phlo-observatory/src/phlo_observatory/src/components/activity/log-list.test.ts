/** Rows of the log list say where a line is from once, and stay apart when they say the same. */
import { describe, expect, it } from 'vitest'
import { unusualRows } from './log-list'
import type { ActivityLogs } from '@/lib/data/api/activity'

const item = (subject: string, text: string) => ({
  kind: 'failed',
  at: '2026-12-23T19:41:50Z',
  subject,
  text,
  count: 1,
  run_id: 'r1',
  reason_id: null,
  tables: [] as Array<string>,
  table_count: 0,
  file_count: 0,
  domains: [],
})
const rows = (...unusual: Array<ReturnType<typeof item>>) =>
  unusualRows({ unusual } as unknown as ActivityLogs)

describe('unusual lines', () => {
  it('does not say the same thing as a name and as a text', () => {
    const said = 'orders: a check failed'
    expect(rows(item(said, said))[0]).toMatchObject({
      from: 'orders',
      text: 'a check failed',
    })
    expect(rows(item('gold/orders', 'No rows: 0'))[0]).toMatchObject({
      from: 'orders',
      text: 'No rows: 0',
    })
  })

  it('names the table that a failure stopped, and keeps every word for the pane', () => {
    const failed = item('No such file: source/3.csv', 'IOError: No such file')
    expect(
      rows({ ...failed, tables: ['raw/orders'], table_count: 1 })[0],
    ).toMatchObject({
      from: 'orders',
      text: 'No such file: source/3.csv',
      full: 'IOError: No such file',
    })
    expect(
      rows({ ...failed, tables: ['a', 'b'], table_count: 9 })[0]?.from,
    ).toBe('9 tables')
  })

  it('keeps two rows with the same words apart', () => {
    const [first, second] = rows(item('a', 'b'), item('a', 'b'))
    expect(first?.id).not.toBe(second?.id)
  })
})
