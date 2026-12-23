/** Pure notebook logic: cell factories, staleness, outline and the tables SQL cells read. */
import type {
  CellRun,
  NotebookCellData,
  QueryEngineInfo,
} from '@/lib/data/api/notebooks'

export type NotebookCell = NotebookCellData
export type CellKind = NotebookCell['kind']

/** What one run of a cell produced in this browser session. */
export type CellState = {
  status: 'running' | 'ok' | 'error' | 'timeout' | 'cancelled'
  /** Order of this run among all runs in the session; drives staleness. */
  seq: number
  at: number
  run?: CellRun
  /** The lakehouse had more rows than the preview limit returned. */
  capped?: boolean
  message?: string
  /** Kept from an earlier session: who ran it, and the source that produced it. */
  saved?: { actor: string; sourceSha256: string }
}

export const RESULT_NAME = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/

export function newCellId() {
  const bytes = new Uint8Array(4)
  globalThis.crypto.getRandomValues(bytes)
  return `c${Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')}`
}

/** A name nothing else in the notebook uses yet, such as `query_2`. */
export function freeName(cells: ReadonlyArray<NotebookCell>, stem: string) {
  const taken = new Set(cells.map((cell) => cell.name).filter(Boolean))
  for (let n = 1; ; n++) if (!taken.has(`${stem}_${n}`)) return `${stem}_${n}`
}

export function newCell(
  cells: ReadonlyArray<NotebookCell>,
  kind: CellKind,
): NotebookCell {
  if (kind === 'sql')
    return {
      id: newCellId(),
      kind,
      source: 'SELECT 1',
      name: freeName(cells, 'query'),
      engine: 'lakehouse',
    }
  if (kind === 'python')
    return { id: newCellId(), kind, source: '', name: null, engine: null }
  return { id: newCellId(), kind, source: '', name: null, engine: null }
}

/** A question and the SQL that answers it, for the end of a notebook. */
export function questionCells(
  cells: ReadonlyArray<NotebookCell>,
  { title, sql }: { title: string; sql: string },
): Array<NotebookCell> {
  return [
    {
      ...newCell(cells, 'markdown'),
      source: `${cells.length ? '##' : '#'} ${title}`,
    },
    { ...newCell(cells, 'sql'), source: sql, name: freeName(cells, 'answer') },
  ]
}

/** The name, or the first of "name-2", "name-3" that no notebook has. */
export function freeFile(paths: ReadonlyArray<string>, name: string) {
  if (!paths.includes(`${name}.ipynb`)) return name
  for (let n = 2; ; n++)
    if (!paths.includes(`${name}-${n}.ipynb`)) return `${name}-${n}`
}

export function starterCells(): Array<NotebookCell> {
  return [
    {
      id: newCellId(),
      kind: 'markdown',
      source: '# New notebook\n\nWhat question does this notebook answer?',
      name: null,
      engine: null,
    },
    {
      id: newCellId(),
      kind: 'sql',
      source: 'SELECT 1 AS answer',
      name: 'query_1',
      engine: 'lakehouse',
    },
  ]
}

/** `engine` is the lakehouse query engine's display name, when one is installed. */
export function cellLabel(cell: NotebookCell, engine?: string | null) {
  if (cell.kind === 'python') return 'Python'
  if (cell.kind === 'sql')
    return cell.engine === 'duckdb'
      ? 'SQL · DuckDB'
      : `SQL · ${engine ?? 'lakehouse'}`
  return 'Text'
}

/** `lakehouse:<engine>` for a lakehouse SQL cell ('' is the selected engine), or `duckdb`. */
export type EngineChoice = 'duckdb' | `lakehouse:${string}`

export function engineChoice(cell: NotebookCell): EngineChoice {
  return cell.engine === 'duckdb'
    ? 'duckdb'
    : `lakehouse:${cell.query_engine ?? ''}`
}

/** The cell fields a choice sets; picking the selected engine follows it if it changes. */
export function engineChange(choice: EngineChoice): Partial<NotebookCell> {
  if (choice === 'duckdb') return { engine: 'duckdb', query_engine: null }
  return {
    engine: 'lakehouse',
    query_engine: choice.slice('lakehouse:'.length) || null,
  }
}

/**
 * What a SQL cell can run on: the selected engine, every other installed engine
 * that can run here, and DuckDB on the notebook's own results. An engine the
 * cell names that is not installed stays listed, marked, so it is never swapped.
 */
export function engineChoices(
  cell: NotebookCell,
  engines: {
    selected: QueryEngineInfo
    engines: ReadonlyArray<QueryEngineInfo>
  } | null,
): Array<{ value: EngineChoice; label: string }> {
  const selected = engines?.selected
  const others = (engines?.engines ?? []).filter(
    (engine) =>
      engine.name && engine.available && engine.name !== selected?.name,
  )
  const options: Array<{ value: EngineChoice; label: string }> = [
    {
      value: 'lakehouse:',
      label: selected?.label ? `${selected.label} (default)` : 'Default engine',
    },
    ...others.map((engine) => ({
      value: `lakehouse:${engine.name}` as EngineChoice,
      label: engine.label ?? (engine.name as string),
    })),
  ]
  const picked = cell.engine === 'duckdb' ? null : cell.query_engine
  if (
    picked &&
    !options.some((option) => option.value === `lakehouse:${picked}`)
  ) {
    const known = engines?.engines.find((engine) => engine.name === picked)
    const name = known?.label ?? picked
    options.push({
      value: `lakehouse:${picked}`,
      label: picked === selected?.name ? name : `${name} (not available)`,
    })
  }
  options.push({ value: 'duckdb', label: 'DuckDB on notebook results' })
  return options
}

/** Whether `source` mentions `name` as a whole identifier. */
export function mentions(source: string, name: string) {
  return new RegExp(`(^|[^A-Za-z0-9_.])${name}(?![A-Za-z0-9_])`).test(source)
}

/**
 * A cell is stale when a result it reads was made again after the cell last ran.
 * Returns the id of the newer upstream cell, keyed by the stale cell's id.
 */
export function staleCells(
  cells: ReadonlyArray<NotebookCell>,
  states: Readonly<Record<string, CellState | undefined>>,
): Map<string, string> {
  const stale = new Map<string, string>()
  for (const cell of cells) {
    const mine = states[cell.id]
    if (cell.kind === 'markdown' || !mine || mine.status === 'running') continue
    if (cell.kind === 'sql' && cell.engine !== 'duckdb') continue
    for (const other of cells) {
      if (other.id === cell.id || !other.name) continue
      const theirs = states[other.id]
      if (
        theirs &&
        theirs.status === 'ok' &&
        theirs.seq > mine.seq &&
        mentions(cell.source, other.name)
      ) {
        stale.set(cell.id, other.id)
        break
      }
    }
  }
  return stale
}

/** Lakehouse tables a lakehouse SQL cell reads, from its FROM and JOIN clauses. */
export function sqlReads(source: string): Array<string> {
  const text = source
    .replace(/--[^\n]*/g, ' ')
    .replace(/\/\*[\s\S]*?\*\//g, ' ')
  const found = new Set<string>()
  const pattern =
    /\b(?:from|join)\s+((?:"[^"]+"|[A-Za-z_][A-Za-z0-9_]*)(?:\.(?:"[^"]+"|[A-Za-z_][A-Za-z0-9_]*)){1,2})/gi
  for (const match of text.matchAll(pattern))
    found.add(match[1].replace(/"/g, ''))
  return [...found]
}

export type OutlineItem =
  | { kind: 'heading'; id: string; text: string; level: number }
  | { kind: 'cell'; id: string; text: string }

export function outline(
  cells: ReadonlyArray<NotebookCell>,
): Array<OutlineItem> {
  const items: Array<OutlineItem> = []
  for (const cell of cells) {
    if (cell.kind === 'markdown') {
      for (const line of cell.source.split('\n')) {
        const heading = /^(#{1,3})\s+(.+)$/.exec(line.trim())
        if (heading)
          items.push({
            kind: 'heading',
            id: cell.id,
            text: heading[2],
            level: heading[1].length,
          })
      }
    } else if (cell.name)
      items.push({ kind: 'cell', id: cell.id, text: cell.name })
  }
  return items
}

export function sameCells(
  a: ReadonlyArray<NotebookCell>,
  b: ReadonlyArray<NotebookCell>,
) {
  return JSON.stringify(a) === JSON.stringify(b)
}

/** Names a new notebook file from what the person typed. */
export function notebookFileName(input: string): string | null {
  const trimmed = input.trim().replace(/\.ipynb$/, '')
  const path = trimmed
    .split('/')
    .map((part) =>
      part
        .trim()
        .replace(/\s+/g, '-')
        .replace(/[^A-Za-z0-9_.-]/g, ''),
    )
    .filter(Boolean)
  if (path.length === 0 || path.some((part) => !/^[A-Za-z0-9_]/.test(part)))
    return null
  return `${path.join('/')}.ipynb`
}

export type TreeNode = {
  name: string
  path: string
  children: Array<TreeNode>
  file: boolean
}

export function notebookTree(paths: ReadonlyArray<string>): Array<TreeNode> {
  const root: Array<TreeNode> = []
  for (const path of paths) {
    let level = root
    const parts = path.split('/')
    parts.forEach((part, index) => {
      const file = index === parts.length - 1
      const at = parts.slice(0, index + 1).join('/')
      let node = level.find((item) => item.name === part && item.file === file)
      if (!node) {
        node = { name: part, path: at, children: [], file }
        level.push(node)
      }
      level = node.children
    })
  }
  const sort = (nodes: Array<TreeNode>) => {
    nodes.sort((a, b) =>
      a.file === b.file ? a.name.localeCompare(b.name) : a.file ? 1 : -1,
    )
    for (const node of nodes) sort(node.children)
  }
  sort(root)
  return root
}

/** Hex SHA-256 of the cell source, the same hash the API keeps beside saved outputs. */
export async function sourceHash(source: string) {
  const digest = await globalThis.crypto.subtle.digest(
    'SHA-256',
    new TextEncoder().encode(source),
  )
  return Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, '0'),
  ).join('')
}

/** One requirement per line; blank lines and # comments are ignored. */
export function parsePackages(text: string): Array<string> {
  return text
    .split('\n')
    .map((line) => line.replace(/#.*$/, '').trim())
    .filter(Boolean)
}

export const CRON_PRESETS = [
  { cron: '0 * * * *', label: 'Every hour' },
  { cron: '0 6 * * *', label: 'Every day at 06:00' },
  { cron: '0 7 * * 1-5', label: 'Weekdays at 07:00' },
  { cron: '0 6 * * 1', label: 'Mondays at 06:00' },
] as const

const DAYS = [
  'Sundays',
  'Mondays',
  'Tuesdays',
  'Wednesdays',
  'Thursdays',
  'Fridays',
  'Saturdays',
]

/** Plain words for the common cron shapes; anything else is shown as written. */
export function describeCron(cron: string): string {
  const preset = CRON_PRESETS.find((item) => item.cron === cron.trim())
  if (preset) return preset.label
  const parts = cron.trim().split(/\s+/)
  if (parts.length !== 5) return cron
  const [minute, hour, dom, month, dow] = parts
  if (
    !/^\d+$/.test(minute) ||
    !/^\d+$/.test(hour) ||
    dom !== '*' ||
    month !== '*'
  )
    return cron
  const time = `${hour.padStart(2, '0')}:${minute.padStart(2, '0')}`
  if (dow === '*') return `Every day at ${time}`
  if (dow === '1-5') return `Weekdays at ${time}`
  if (/^[0-6]$/.test(dow)) return `${DAYS[Number(dow)]} at ${time}`
  return cron
}

/** The model name a cell would promote to by default. */
export function modelName(cell: NotebookCell) {
  const stem = (cell.name ?? 'notebook_model')
    .toLowerCase()
    .replace(/[^a-z0-9_]/g, '_')
    .replace(/^[^a-z_]/, '_$&')
  return stem.slice(0, 64)
}
