/** A table made from a file of orders, for tests of the pages about it. */
import type { FileTable } from './data/api/file-tables'

export function fileTable(changes: Partial<FileTable> = {}): FileTable {
  const column = (
    name: string,
    type: FileTable['columns'][number]['type'],
    different: number,
    lowest: string | null = null,
    highest: string | null = null,
  ) => ({
    name,
    source: name,
    type,
    dates: type === 'date' ? ('day_first' as const) : null,
    different,
    lowest,
    highest,
  })
  return {
    env: 'prod',
    table: 'orders',
    asset_id: 'dlt_orders',
    folder: 'inbox/orders',
    owner: 'sam',
    schedule: null,
    expect_within_hours: null,
    files_late: false,
    columns: [
      column('order_id', 'integer', 200, '1', '200'),
      column('customer', 'string', 60),
      column('country', 'string', 4),
      column('amount', 'number', 199, '12.4', '299.1'),
      column('ordered_at', 'date', 12, '2026-12-01', '2026-12-12'),
    ],
    left_out: ['coupon'],
    files: [
      {
        name: 'orders.csv',
        rows: 200,
        byte_count: 6000,
        modified_at: '2026-12-23T07:00:00Z',
        new_columns: [],
      },
    ],
    row_count: 200,
    problem_count: 0,
    bad_row_count: 0,
    problems: [],
    set_aside_count: 0,
    checks: [],
    suggested: [
      {
        column: 'country',
        rule: 'required',
        value: null,
        worth_it: true,
        seen: 200,
      },
      {
        column: 'amount',
        rule: 'maximum',
        value: 500,
        worth_it: false,
        seen: 299.1,
      },
    ],
    written: [
      'domains/files/ingest/orders.yml',
      'domains/files/ingest/orders.py',
    ],
    description: 'table: orders\ncolumns:\n- name: country\n  type: string\n',
    is_sample: true,
    can_practise: true,
    ...changes,
  }
}

/** The same table after a file with one order that has no country. */
export const brokenFileTable = (changes: Partial<FileTable> = {}) =>
  fileTable({
    checks: [{ column: 'country', rule: 'required', value: null }],
    files: [
      ...fileTable().files,
      {
        name: 'next.csv',
        rows: 23,
        byte_count: 700,
        modified_at: '2026-12-23T07:00:00Z',
        new_columns: [],
      },
    ],
    row_count: 222,
    problem_count: 1,
    bad_row_count: 1,
    problems: [
      {
        file: 'next.csv',
        row: 15,
        column: 'country',
        rule: 'required',
        message: 'country is empty.',
        values: {
          order_id: '214',
          customer: 'cust42',
          country: '',
          amount: '64.20',
          ordered_at: '13/12/2026',
        },
      },
    ],
    can_practise: false,
    ...changes,
  })
