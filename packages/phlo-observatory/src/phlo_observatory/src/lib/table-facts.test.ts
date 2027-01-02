/** Checks what a table's page says about it, above all when little is known. */
import { describe, expect, it } from 'vitest'
import {
  checksOf,
  freshness,
  happenings,
  hiddenHere,
  hiddenWords,
  inSql,
  rightness,
  schemaChanges,
  typeWords,
} from './table-facts'
import { updatedWords } from './table-words'
import { about, listed, now } from './table.fixture'
import type {
  AssetChecks,
  AssetSnapshots,
  TableAccess,
} from './data/api/assets'

const zone = 'UTC'
const day = 86_400

const execution = (
  check_name: string,
  timestamp: string,
  passed: boolean | null,
  failed?: number,
): AssetChecks['executions'][number] => ({
  check_name,
  timestamp,
  passed,
  run_id: timestamp,
  status: 'SUCCEEDED',
  severity: null,
  metadata:
    failed === undefined ? [] : [{ label: 'failed_count', value: failed }],
})
const checks = (more: Partial<AssetChecks>): AssetChecks => ({
  env: 'prod',
  history: { status: 'complete', unverifiable_checks: [] },
  definitions: [{ name: 'not_null_id', description: null }],
  executions: [],
  ...more,
})

describe('the list of tables', () => {
  it('says when each was updated, and what is wrong', () => {
    const words = (more: Parameters<typeof listed>[0]) =>
      updatedWords(listed(more), zone, now)
    expect(words({})).toBe('09:30')
    expect(words({ state: 'stopped' })).toBe('09:30, failed')
    expect(words({ state: 'late' })).toBe('09:30, late')
    expect(words({ state: 'never_loaded', updated_at: null })).toBe(
      'Never loaded',
    )
  })
})

describe('is it up to date', () => {
  const limited = listed({ late_after_seconds: day })

  it('says yes only when something says how often it should load', () => {
    expect(freshness(about({ table: limited }), zone, now)).toMatchObject({
      tone: 'ok',
      words: 'Yes',
      more: 'Loaded 09:30, expected every day',
    })
    expect(freshness(about(), zone, now).words).toBe('Its last load worked')
  })

  it('says when a stopped table is being tried again', () => {
    const stop = {
      reason_id: 'r',
      title: 'shop-db did not answer',
      run_id: 'run-2',
      retrying: false,
    }
    const table = listed({ state: 'stopped' })
    expect(
      freshness(about({ table, stopped_by: stop }), zone, now),
    ).toMatchObject({ tone: 'bad', words: 'No, the last load failed' })
    expect(
      freshness(
        about({ table, stopped_by: { ...stop, retrying: true } }),
        zone,
        now,
      ),
    ).toMatchObject({ tone: 'warn' })
  })
})

describe('is it right', () => {
  const fact = (data: AssetChecks) => rightness(checksOf(data), zone, now)

  it('goes by the latest result, whatever order they come in', () => {
    const data = checks({
      executions: [
        execution('not_null_id', '2026-12-22T11:00:00Z', false, 3),
        execution('not_null_id', '2026-12-21T11:00:00Z', true),
      ],
    })
    expect(fact(data)).toMatchObject({ tone: 'bad', words: 'Its check fails' })
    expect(checksOf(data)[0]).toMatchObject({
      words: 'Not null id',
      wrong: 3,
      at: '2026-12-22T11:00:00Z',
    })
  })

  it('never calls a table right without a result', () => {
    expect(fact(checks({}))).toMatchObject({
      tone: 'neutral',
      words: 'Not checked yet',
    })
    expect(fact(checks({ definitions: [] }))).toMatchObject({
      tone: 'neutral',
      words: 'Nobody has said',
    })
    expect(
      fact(
        checks({
          executions: [execution('not_null_id', '2026-12-22T11:00:00Z', null)],
        }),
      ),
    ).toMatchObject({ tone: 'warn', words: 'Its check could not run' })
  })

  it('shows no result that may be about another environment', () => {
    const data = checks({
      history: { status: 'partial', unverifiable_checks: ['not_null_id'] },
      executions: [execution('not_null_id', '2026-12-22T11:00:00Z', true)],
    })
    expect(checksOf(data)[0]).toMatchObject({
      outcome: 'not_known',
      at: null,
      history: [],
    })
    expect(fact(data).tone).toBe('neutral')
  })

  it('says how many pass when some have not run', () => {
    expect(
      fact(
        checks({
          definitions: [
            { name: 'a', description: null },
            { name: 'b', description: null },
          ],
          executions: [execution('a', '2026-12-22T11:00:00Z', true)],
        }),
      ).words,
    ).toBe('1 of 2 checks pass')
  })
})

describe('what is hidden', () => {
  const access = (
    applies_to: 'readers' | 'nobody',
    in_observatory = true,
  ): TableAccess => ({
    env: 'prod',
    table_name: 'raw.customers',
    status: 'protected',
    message: null,
    policies: [],
    hidden_from_you: {
      table: 'raw.customers',
      catalog: null,
      users: null,
      except_users: null,
      roles: ['analyst'],
      except_roles: null,
      column_masks: [
        { column: 'Email', mask: 'NULL', label: null, earlier: false },
        // Made by the model before, and not in the table.
        { column: 'mail', mask: null, label: 'personal', earlier: true },
      ],
      row_filter: null,
    },
    enforcers: [
      {
        engine: 'any',
        selected: true,
        surfaces: [
          {
            name: 's',
            description: '',
            applies_to,
            in_observatory,
            gap: null,
          },
        ],
      },
    ],
    people: null,
    still_open: [],
    unenforced_engines: [],
    allow_listed_readers: [],
    allow_listed_denied: [],
    labels: [],
    not_followed: null,
  })

  it('is what whoever looks cannot see', () => {
    const hidden = hiddenHere(access('readers'), [{ name: 'email' }])
    expect(hidden?.masks.get('email')).toBe('NULL')
    expect(hidden && hiddenWords(hidden)).toBe(
      '1 column is hidden from you. Every row is still there.',
    )
    expect(hiddenHere(access('readers', false), [{ name: 'email' }])).toBeNull()
    expect(hiddenHere(access('nobody'), [{ name: 'email' }])).toBeNull()
    expect(hiddenHere(null, [])).toBeNull()
  })
})

describe('what happened to it', () => {
  const versions: AssetSnapshots = {
    env: 'prod',
    nessie_ref: 'main',
    items: [
      {
        snapshot_id: '9007199254740993',
        timestamp_ms: Date.parse('2026-12-22T09:30:00Z'),
        operation: 'append',
        summary: {
          'added-records': '40',
          'total-records': '80',
          'phlo.run_id': 'run-2',
        },
      },
    ],
  }
  const run = (run_id: string, state: 'worked' | 'failed', at: string) => ({
    run_id,
    job_id: 'load',
    state,
    at,
    duration_seconds: 3,
    partition: '2026-12-21',
    reason_id: null,
    reason: state === 'failed' ? 'shop-db did not answer' : null,
  })

  it('puts each version with its run, and the tries that failed between them', () => {
    const all = happenings(
      about({
        runs: [
          run('run-3', 'failed', '2026-12-22T10:00:00Z'),
          run('run-2', 'worked', '2026-12-22T09:29:00Z'),
        ],
      }),
      versions,
    )
    expect(all).toMatchObject([
      { words: 'shop-db did not answer', failed: true, version: null },
      {
        id: '9007199254740993',
        words: 'Added 40 rows',
        rows: 80,
        run: 'run-2',
        partition: '2026-12-21',
      },
    ])
  })

  it('counts from the version before in a lake that keeps only totals', () => {
    const version = (
      id: string,
      minute: string,
      rows: string,
      parent: string | null,
      by?: string,
    ) => ({
      snapshot_id: id,
      parent_id: parent,
      timestamp_ms: Date.parse(`2026-12-22T09:${minute}:58Z`),
      operation: 'overwrite',
      summary: {
        'total-records': rows,
        ...(by ? { 'phlo.changed_by': by } : {}),
      },
    })
    const all = happenings(
      about({
        runs: [
          run('run-3', 'worked', '2026-12-22T09:43:00Z'),
          run('run-2', 'worked', '2026-12-22T09:30:00Z'),
        ],
      }),
      {
        env: 'prod',
        nessie_ref: 'main',
        items: [
          // While run-3 was busy, but a person did it.
          version('5', '42', '65', '4', 'ann'),
          version('4', '40', '70', '3'),
          version('3', '35', '80', '2'),
          version('2', '29', '80', '1'),
          version('1', '20', '40', null),
        ],
      },
    )
    expect(all.map(({ words, run: by }) => [words, by])).toEqual([
      ['Loaded', 'run-3'],
      ['5 fewer rows, with SQL by ann', null],
      ['10 fewer rows', null],
      ['Same number of rows', null],
      ['40 more rows', 'run-2'],
      ['Began with 40 rows', null],
    ])
  })

  it('shows the runs when the store keeps no versions', () => {
    expect(
      happenings(
        about({ runs: [run('run-2', 'worked', '2026-12-22T09:29:00Z')] }),
        null,
      ),
    ).toMatchObject([{ words: 'Loaded', failed: false, rows: null }])
  })
})

describe('columns', () => {
  it('says what each version changed', () => {
    const field = (name: string, type = 'string') => ({
      name,
      type,
      required: false,
    })
    expect(
      schemaChanges([
        { schema_id: 0, fields: [field('id'), field('old')] },
        { schema_id: 1, fields: [field('id', 'long'), field('new')] },
      ]).map(({ words }) => words),
    ).toEqual([
      ['Added new', 'Removed old', 'Changed id from string to long'],
      ['Started with 2 columns'],
    ])
  })

  it.each([
    ['decimal(18,2)', 'Number'],
    ['timestamp(6) with time zone', 'Date and time'],
    ['array(varchar)', 'List'],
    ['bigint', 'Whole number'],
    [null, 'Not known'],
  ])('calls %s %s', (type, words) => expect(typeWords(type)).toBe(words))

  it('quotes only the names that need it', () => {
    expect(inSql('raw.sales_orders')).toBe('raw.sales_orders')
    expect(inSql('raw.Sales-Orders')).toBe('raw."Sales-Orders"')
  })
})
