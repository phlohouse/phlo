/** Covers notebook cell naming, staleness, outline and the tables Trino cells read. */
import { describe, expect, it } from 'vitest'
import {
  cellLabel,
  describeCron,
  engineChange,
  engineChoice,
  engineChoices,
  freeName,
  mentions,
  modelName,
  newCell,
  notebookFileName,
  notebookTree,
  outline,
  parsePackages,
  sourceHash,
  sqlReads,
  staleCells,
} from './notebook'
import type { CellState, NotebookCell } from './notebook'

const cell = (
  id: string,
  kind: NotebookCell['kind'],
  source: string,
  name: string | null = null,
  engine: NotebookCell['engine'] = kind === 'sql' ? 'trino' : null,
): NotebookCell => ({ id, kind, source, name, engine })
const ran = (seq: number, status: CellState['status'] = 'ok'): CellState => ({
  status,
  seq,
  at: 0,
})

describe('notebook cells', () => {
  it('gives new SQL cells a free result name', () => {
    const cells = [cell('a', 'sql', 'SELECT 1', 'query_1')]
    expect(freeName(cells, 'query')).toBe('query_2')
    const added = newCell(cells, 'sql')
    expect(added).toMatchObject({
      kind: 'sql',
      name: 'query_2',
      engine: 'lakehouse',
    })
    expect(newCell(cells, 'python').name).toBeNull()
  })

  it('labels SQL cells with the query engine they run on', () => {
    const sql = cell('a', 'sql', 'SELECT 1', 'query_1')
    expect(cellLabel(sql, 'ClickHouse')).toBe('SQL · ClickHouse')
    expect(cellLabel(sql)).toBe('SQL · lakehouse')
    expect(cellLabel({ ...sql, engine: 'duckdb' }, 'ClickHouse')).toBe(
      'SQL · DuckDB',
    )
  })

  it('lets a SQL cell pick any installed engine without swapping one it names', () => {
    const engine = (name: string, label: string, available = true) => ({
      name,
      label,
      dialect: name,
      available,
      catalog_browser: false,
    })
    const engines = {
      selected: engine('trino', 'Trino'),
      engines: [
        engine('clickhouse', 'ClickHouse'),
        engine('duckdb', 'DuckDB', false),
        engine('trino', 'Trino'),
      ],
    }
    const sql = cell('a', 'sql', 'SELECT 1', 'query_1')
    expect(engineChoices(sql, engines)).toEqual([
      { value: 'lakehouse:', label: 'Trino (default)' },
      { value: 'lakehouse:clickhouse', label: 'ClickHouse' },
      { value: 'duckdb', label: 'DuckDB on notebook results' },
    ])
    const gone = { ...sql, query_engine: 'spark' }
    expect(engineChoices(gone, engines)).toContainEqual({
      value: 'lakehouse:spark',
      label: 'spark (not available)',
    })
    expect(engineChoice(gone)).toBe('lakehouse:spark')
    expect(engineChoice({ ...sql, engine: 'duckdb' })).toBe('duckdb')
    expect(engineChange('lakehouse:clickhouse')).toEqual({
      engine: 'lakehouse',
      query_engine: 'clickhouse',
    })
    expect(engineChange('lakehouse:')).toEqual({
      engine: 'lakehouse',
      query_engine: null,
    })
    expect(engineChange('duckdb')).toEqual({
      engine: 'duckdb',
      query_engine: null,
    })
  })

  it('matches names as whole identifiers only', () => {
    expect(mentions('SELECT * FROM trials', 'trials')).toBe(true)
    expect(mentions('trials_2 = 1', 'trials')).toBe(false)
    expect(mentions('gold.trials', 'trials')).toBe(false)
    expect(mentions('x = trials.starts', 'trials')).toBe(true)
  })

  it('marks a cell stale when a result it reads ran again later', () => {
    const cells = [
      cell('q', 'sql', 'SELECT 1', 'trials'),
      cell('py', 'python', 'growth = trials.head()', 'growth'),
      cell('dd', 'sql', 'SELECT * FROM growth', 'share', 'duckdb'),
      cell('other', 'python', 'x = 1'),
    ]
    expect(
      staleCells(cells, { q: ran(1), py: ran(2), dd: ran(3), other: ran(4) })
        .size,
    ).toBe(0)
    const stale = staleCells(cells, {
      q: ran(5),
      py: ran(2),
      dd: ran(3),
      other: ran(4),
    })
    expect([...stale]).toEqual([['py', 'q']])
    // A failed rerun does not make readers stale.
    expect(staleCells(cells, { q: ran(5, 'error'), py: ran(2) }).size).toBe(0)
  })

  it('lists lakehouse tables from FROM and JOIN, ignoring comments', () => {
    expect(
      sqlReads(
        '-- FROM old.table\nSELECT * FROM gold.cgt_trial_starts t JOIN lake.silver."sites" s ON true',
      ),
    ).toEqual(['gold.cgt_trial_starts', 'lake.silver.sites'])
    expect(sqlReads('SELECT * FROM trials')).toEqual([])
  })

  it('builds an outline from headings and named cells', () => {
    expect(
      outline([
        cell('m', 'markdown', '# Title\n\ntext\n## Part'),
        cell('q', 'sql', 'SELECT 1', 'trials'),
        cell('p', 'python', 'x = 1'),
      ]),
    ).toEqual([
      { kind: 'heading', id: 'm', text: 'Title', level: 1 },
      { kind: 'heading', id: 'm', text: 'Part', level: 2 },
      { kind: 'cell', id: 'q', text: 'trials' },
    ])
  })

  it('turns typed names into safe notebook paths', () => {
    expect(notebookFileName('market/New analysis')).toBe(
      'market/New-analysis.ipynb',
    )
    expect(notebookFileName('scratch.ipynb')).toBe('scratch.ipynb')
    expect(notebookFileName('../etc')).toBeNull()
    expect(notebookFileName('  ')).toBeNull()
  })

  it('groups paths into folders before files', () => {
    const tree = notebookTree([
      'b.ipynb',
      'market/a.ipynb',
      'market/qc/c.ipynb',
    ])
    expect(tree.map((node) => node.name)).toEqual(['market', 'b.ipynb'])
    expect(tree[0].children.map((node) => node.path)).toEqual([
      'market/qc',
      'market/a.ipynb',
    ])
  })
})

describe('notebook settings helpers', () => {
  it('reads one requirement per line and ignores comments', () => {
    expect(
      parsePackages('scikit-learn>=1.5\n\n# plots\nstatsmodels  # stats\n'),
    ).toEqual(['scikit-learn>=1.5', 'statsmodels'])
  })

  it('describes common cron shapes and leaves others as written', () => {
    expect(describeCron('0 6 * * 1')).toBe('Mondays at 06:00')
    expect(describeCron('30 7 * * 1-5')).toBe('Weekdays at 07:30')
    expect(describeCron('15 9 * * *')).toBe('Every day at 09:15')
    expect(describeCron('*/5 * * * *')).toBe('*/5 * * * *')
  })

  it('hashes source the way the API does', async () => {
    expect(await sourceHash('SELECT 1')).toBe(
      'e004ebd5b5532a4b85984a62f8ad48a81aa3460c1ca07701f386135d72cdecf5',
    )
  })

  it('names a promoted model from the cell result name', () => {
    expect(modelName(cell('a', 'sql', 'SELECT 1', 'Trial_Starts'))).toBe(
      'trial_starts',
    )
    expect(modelName(cell('b', 'sql', 'SELECT 1', '2024_view'))).toBe(
      '_2024_view',
    )
  })
})
