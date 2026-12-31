/** One notebook cell: header, editor, what it reads, its outputs and its result table. */
import * as React from 'react'
import {
  ArrowDownIcon,
  ArrowUpIcon,
  EllipsisIcon,
  FileTextIcon,
  Loader2Icon,
  PencilIcon,
  PlayIcon,
  TableIcon,
  Trash2Icon,
} from 'lucide-react'
import {
  RESULT_NAME,
  cellLabel,
  engineChange,
  engineChoice,
  engineChoices,
} from '@/lib/notebook'
import { AskLine, FixButton, useSqlWriter } from '@/components/ask/ask-line'
import { CellEditor } from '@/components/notebooks/cell-editor'
import { Markdown } from '@/components/notebooks/markdown'
import {
  ResultsChart,
  ResultsGrid,
  ResultsPivot,
} from '@/components/query/result-views'
import { Badge } from '@/components/ui/badge'
import { Select } from '@/components/ui/select'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { Segmented } from '@/components/ui/toggle-group'
import { Dot } from '@/components/phlo/status'
import { moment, span, useTimeZone } from '@/lib/time'
import { cn } from '@/lib/utils'
import { counted } from '@/lib/words'
import { Notice } from '@/components/ui/notice'
import { Input } from '@/components/ui/input'
import {
  onSelectedEngine,
  useEngineLabel,
  useQueryEngines,
} from './engine-label'
import type { CellState, EngineChoice, NotebookCell } from '@/lib/notebook'
import type { CellRun, CellTable } from '@/lib/data/api/notebooks'
import type { QueryResult } from '@/lib/data/api/query'
import type { SqlWriter } from '@/components/ask/ask-line'
import type { CompletionSource } from '@codemirror/autocomplete'

function asResult(table: CellTable): QueryResult {
  return {
    columns: table.columns,
    rows: table.rows,
    has_more: table.row_count > table.rows.length,
  }
}

const verbs: Record<Exclude<CellState['status'], 'running'>, string> = {
  ok: 'Ran',
  timeout: 'Took too long',
  cancelled: 'Stopped',
  error: 'Failed',
}

function statusTone(status: CellState['status']) {
  if (status === 'ok') return 'ok' as const
  if (status === 'error') return 'bad' as const
  return 'warn' as const
}

function RunStatus({ state }: { state?: CellState }) {
  const zone = useTimeZone()
  if (!state) return null
  const took = state.run ? span(state.run.duration_ms / 1000) : null
  if (state.status === 'running')
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
        <Loader2Icon className="size-3 animate-spin" /> Running
        {took ? `, ${took}` : ''}
      </span>
    )
  const at = moment(new Date(state.at).toISOString(), zone, Date.now())
  const worked = state.status === 'ok'
  return (
    <span
      className="inline-flex items-center gap-1.5 text-xs whitespace-nowrap text-muted-foreground"
      title={
        state.saved ? `Kept from a run by ${state.saved.actor}` : undefined
      }
    >
      <Dot tone={statusTone(state.status)} />
      {state.saved ? 'Last run' : verbs[state.status]} {at}
      {worked && took ? `, ${took}` : ''}
    </span>
  )
}

/** A query engine's own code, such as COLUMN_NOT_FOUND. The text already says it. */
const engineCode = /^[A-Z][A-Z_]+$/

function Outputs({ run, writer }: { run: CellRun; writer?: SqlWriter }) {
  const shown = run.outputs.filter(
    (output) =>
      output.type !== 'stream' ||
      (output.text && output.text.trim().length > 0),
  )
  if (shown.length === 0 && !run.truncated) return null
  return (
    <div className="flex flex-col gap-1.5 border-t border-line-soft px-3.5 py-2.5">
      {shown.map((output, index) => {
        if (output.type === 'image' && output.png)
          return (
            <img
              key={index}
              src={`data:image/png;base64,${output.png}`}
              alt="Figure from this cell"
              className="max-w-full self-start rounded-md bg-white"
            />
          )
        if (output.type === 'error')
          return (
            <Notice tone="bad" key={index}>
              {engineCode.test(output.ename ?? '') ? (
                output.text
              ) : (
                <>
                  <strong className="font-medium">
                    {output.ename ?? 'Error'}
                  </strong>
                  <pre className="m-0 mt-1 max-h-72 overflow-auto font-mono text-[12px] leading-5 whitespace-pre-wrap text-text-2">
                    {output.text}
                  </pre>
                </>
              )}
              {writer?.ready ? (
                <div className="mt-2">
                  <FixButton writer={writer} error={output.text ?? ''} />
                </div>
              ) : null}
            </Notice>
          )
        return (
          <pre
            key={index}
            className={cn(
              'm-0 max-h-72 overflow-auto font-mono text-[12.5px] leading-5 whitespace-pre-wrap',
              output.name === 'stderr' ? 'text-warn-ink' : 'text-text-2',
            )}
          >
            {output.text}
          </pre>
        )
      })}
      {run.truncated ? (
        <p className="text-xs text-muted-foreground">
          Output was cut at 200,000 characters.
        </p>
      ) : null}
    </div>
  )
}

function TableOutput({
  table,
  name,
  capped,
}: {
  table: CellTable
  name: string | null
  capped?: boolean
}) {
  const [view, setView] = React.useState<'results' | 'chart' | 'pivot'>(
    'results',
  )
  const result = asResult(table)
  const total = table.row_count
  return (
    <div className="border-t border-line-soft">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2">
        <Segmented
          aria-label="Show the answer as"
          value={view}
          onValueChange={setView}
          options={[
            { value: 'results', label: counted(total, 'row') },
            { value: 'chart', label: 'Chart' },
            { value: 'pivot', label: 'Pivot' },
          ]}
        />
      </div>
      {view === 'results' ? (
        <div className="flex max-h-[320px] flex-col border-t border-line-soft">
          <ResultsGrid result={result} />
        </div>
      ) : view === 'chart' ? (
        <div className="flex h-[420px] flex-col border-t border-line-soft">
          <ResultsChart result={result} />
        </div>
      ) : (
        <div className="flex max-h-[360px] flex-col overflow-auto border-t border-line-soft">
          <ResultsPivot result={result} />
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line-soft px-3.5 py-2 text-xs text-muted-foreground">
        <span>
          Showing {table.rows.length} of {total} rows
        </span>
        {name ? (
          <span>
            In Python as <code className="font-mono text-link">{name}</code>
            {capped ? ', cut at the notebook row limit' : ''}
          </span>
        ) : null}
      </div>
    </div>
  )
}

export type CellActions = {
  change: (patch: Partial<NotebookCell>) => void
  run: () => void
  move: (by: -1 | 1) => void
  remove: () => void
  select: () => void
  /** Keep this SQL cell's answer as a table of the project */
  makeTable?: () => void
  /** Leave it out where reports are turned off, or for someone who may not write one. */
  makeReport?: () => void
}

type CellProps = {
  cell: NotebookCell
  index: number
  count: number
  state?: CellState
  /** The upstream cell whose newer result makes this one stale */
  staleFrom?: NotebookCell
  selected: boolean
  canRun: boolean
  /** Why runs are not possible, shown on the run button */
  runBlocked?: string
  /** False for people who may read but not change this notebook */
  editable?: boolean
  /** The kept output was made from different source */
  edited?: boolean
  complete?: CompletionSource
  actions: CellActions
}

/** SQL that the project's own engine runs, and not DuckDB beside the notebook. */
function useRunsOnSelected(cell: NotebookCell) {
  const engines = useQueryEngines()
  return (
    cell.kind === 'sql' &&
    cell.engine !== 'duckdb' &&
    onSelectedEngine(engines, cell)
  )
}

function CellMenu({
  cell,
  index,
  count,
  actions,
  editable = true,
  onEdit,
}: Pick<CellProps, 'cell' | 'index' | 'count' | 'actions' | 'editable'> & {
  onEdit?: () => void
}) {
  // Pipeline models run on the selected engine, so only its cells can become one.
  // The queries of a report do too.
  const onSelected = useRunsOnSelected(cell)
  const keepable = onSelected && !!actions.makeTable
  const reportable = onSelected && !!actions.makeReport
  if (!editable && !keepable && !reportable) return null
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={`More for ${cell.name ?? `cell ${index + 1}`}`}
        className="inline-flex size-7 items-center justify-center rounded-md text-text-3 hover:bg-soft hover:text-foreground"
      >
        <EllipsisIcon className="size-4" />
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        {keepable ? (
          <DropdownMenuItem onClick={actions.makeTable}>
            <TableIcon /> Make it a table
          </DropdownMenuItem>
        ) : null}
        {reportable ? (
          <DropdownMenuItem onClick={actions.makeReport}>
            <FileTextIcon /> Make a report
          </DropdownMenuItem>
        ) : null}
        {editable ? <EditItems {...{ index, count, actions, onEdit }} /> : null}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function EditItems({
  index,
  count,
  actions,
  onEdit,
}: Pick<CellProps, 'index' | 'count' | 'actions'> & {
  onEdit?: () => void
}) {
  return (
    <>
      {onEdit ? (
        <DropdownMenuItem onClick={onEdit}>
          <PencilIcon /> Edit text
        </DropdownMenuItem>
      ) : null}
      <DropdownMenuItem disabled={index === 0} onClick={() => actions.move(-1)}>
        <ArrowUpIcon /> Move up
      </DropdownMenuItem>
      <DropdownMenuItem
        disabled={index === count - 1}
        onClick={() => actions.move(1)}
      >
        <ArrowDownIcon /> Move down
      </DropdownMenuItem>
      <DropdownMenuSeparator />
      <DropdownMenuItem onClick={actions.remove}>
        <Trash2Icon /> Delete cell
      </DropdownMenuItem>
    </>
  )
}

function TextCell(props: CellProps) {
  const { cell, index, selected, actions, editable = true } = props
  const [editing, setEditing] = React.useState(
    editable && cell.source.trim() === '',
  )
  const menu = <CellMenu {...props} onEdit={() => setEditing(true)} />
  return (
    <section
      id={`cell-${cell.id}`}
      aria-label={`Text cell ${index + 1}`}
      onFocusCapture={actions.select}
      className={cn(
        'group relative scroll-mt-4 rounded-[10px] border border-transparent',
        editing && 'border-border bg-card',
        selected && !editing && 'border-line',
      )}
    >
      {editing ? (
        <>
          <div className="flex items-center gap-2 border-b border-line-soft px-3 py-1.5">
            <Badge variant="outline" size="sm">
              Text
            </Badge>
            <span className="ml-auto" />
            <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
              Done
            </Button>
            {menu}
          </div>
          <CellEditor
            value={cell.source}
            onChange={(source) => actions.change({ source })}
            onRun={() => setEditing(false)}
            language="text"
            label={`Text for cell ${index + 1}`}
          />
        </>
      ) : (
        <div className="flex items-start gap-2 px-0.5 py-1">
          {/* Its links and tables take the keyboard themselves, so the button to edit is beside them. */}
          <div
            role="presentation"
            onDoubleClick={() => editable && setEditing(true)}
            className={cn('min-w-0 flex-1', editable && 'cursor-text')}
          >
            {cell.source.trim() ? (
              <Markdown source={cell.source} />
            ) : (
              <span className="text-[13px] text-faint">Empty text cell</span>
            )}
          </div>
          <div className="flex items-center opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100">
            {editable ? (
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Edit text cell ${index + 1}`}
                onClick={() => setEditing(true)}
              >
                <PencilIcon />
              </Button>
            ) : null}
            {menu}
          </div>
        </div>
      )}
    </section>
  )
}

function NameField({
  cell,
  index,
  onChange,
  readOnly,
}: {
  cell: NotebookCell
  index: number
  onChange: (name: string | null) => void
  readOnly: boolean
}) {
  const [draft, setDraft] = React.useState(cell.name ?? '')
  React.useEffect(() => setDraft(cell.name ?? ''), [cell.name])
  const valid = draft === '' || RESULT_NAME.test(draft)
  return (
    <Input
      aria-label={`Result name for cell ${index + 1}`}
      aria-invalid={!valid}
      value={draft}
      readOnly={readOnly}
      className="h-7 w-44 border-transparent bg-transparent px-1.5 font-mono text-[12.5px] hover:border-border focus:border-border"
      placeholder={cell.kind === 'sql' ? 'name' : 'name the answer'}
      maxLength={64}
      onChange={(event) => setDraft(event.target.value)}
      onBlur={() => {
        // SQL results always need a name: the kernel binds rows under it.
        if (!valid || (cell.kind === 'sql' && draft === ''))
          return setDraft(cell.name ?? '')
        onChange(draft || null)
      }}
      onKeyDown={(event) => {
        if (event.key === 'Enter') event.currentTarget.blur()
      }}
    />
  )
}

function StaleNote({
  from,
  disabled,
  onRun,
}: {
  from: NotebookCell
  disabled: boolean
  onRun: () => void
}) {
  return (
    <Notice tone="warn" strip className="flex flex-wrap items-center gap-2">
      <span className="min-w-0 flex-1">
        <code className="font-mono">{from.name}</code> ran again after this
        result was made. The result below may be out of date.
      </span>
      <Button size="sm" variant="outline" disabled={disabled} onClick={onRun}>
        Run this cell
      </Button>
    </Notice>
  )
}

function CellResults({
  cell,
  state,
  writer,
}: {
  cell: NotebookCell
  state?: CellState
  writer?: SqlWriter
}) {
  return (
    <>
      {state?.message ? (
        <Notice tone="bad" className="border-t">
          {state.message}
        </Notice>
      ) : null}
      {state?.run ? <Outputs run={state.run} writer={writer} /> : null}
      {state?.run?.table ? (
        <TableOutput
          table={state.run.table}
          name={cell.name}
          capped={state.capped}
        />
      ) : null}
    </>
  )
}

function RunButton({
  label,
  canRun,
  blocked,
  running,
  onRun,
}: {
  label: string
  canRun: boolean
  blocked?: string
  running: boolean
  onRun: () => void
}) {
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      aria-label={`Run ${label}`}
      title={canRun ? 'Run cell (Shift+Enter)' : (blocked ?? 'Kernels are off')}
      disabled={!canRun || running}
      onClick={onRun}
      className="text-primary"
    >
      {running ? (
        <Loader2Icon className="size-3.5 animate-spin" />
      ) : (
        <PlayIcon className="size-3.5 fill-current" />
      )}
    </Button>
  )
}

function CellBadges({ stale, edited }: { stale: boolean; edited: boolean }) {
  return (
    <>
      {stale ? (
        <Badge variant="warn" size="sm">
          Stale
        </Badge>
      ) : null}
      {edited ? (
        <Badge
          variant="outline"
          size="sm"
          title="The code changed after the output below was made"
        >
          Edited since run
        </Badge>
      ) : null}
    </>
  )
}

/** Where a SQL cell runs: the selected engine, another installed engine, or DuckDB in the kernel. */
function EngineSelect({
  cell,
  label,
  onChange,
}: {
  cell: NotebookCell
  label: string
  onChange: (patch: Partial<NotebookCell>) => void
}) {
  const engines = useQueryEngines()
  return (
    <Select<EngineChoice>
      aria-label={`Engine for ${label}`}
      className="h-7 w-auto max-w-56 gap-1.5 rounded-md px-2 text-[12px]"
      value={engineChoice(cell)}
      options={engineChoices(cell, engines)}
      onValueChange={(choice) => onChange(engineChange(choice))}
    />
  )
}

/** The engine picker when the cell is editable SQL, else a label saying what it is. */
function EngineBadge({
  cell,
  label,
  editable,
  onChange,
}: {
  cell: NotebookCell
  label: string
  editable: boolean
  onChange: (patch: Partial<NotebookCell>) => void
}) {
  const engine = useEngineLabel(cell)
  if (cell.kind === 'sql' && editable)
    return <EngineSelect cell={cell} label={label} onChange={onChange} />
  return (
    <Badge variant="outline" size="sm">
      {cellLabel(cell, engine)}
    </Badge>
  )
}

/** The editor, with the line above it that writes SQL while the cell is picked. */
function CellSource({
  props: { cell, selected, canRun, actions, editable = true, complete },
  label,
  writer,
}: {
  props: CellProps
  label: string
  writer: SqlWriter | undefined
}) {
  const engine = useEngineLabel(cell)
  return (
    <>
      {writer && (selected || writer.busy) ? (
        <AskLine writer={writer} run="run the cell" />
      ) : null}
      <CellEditor
        value={cell.source}
        onChange={(source) => actions.change({ source })}
        onRun={canRun ? actions.run : undefined}
        language={cell.kind === 'sql' ? 'sql' : 'python'}
        label={`${cellLabel(cell, engine)} for ${label}`}
        complete={complete}
        readOnly={!editable}
        before={writer?.before}
      />
    </>
  )
}

function CodeCell(props: CellProps) {
  const { cell, index, state, staleFrom, selected, canRun, actions } = props
  const { editable = true, edited, runBlocked } = props
  const engine = useEngineLabel(cell)
  const running = state?.status === 'running'
  const label = cell.name ?? `cell ${index + 1}`
  // SQL is written for the selected engine, from tables that only it can read.
  const written = useRunsOnSelected(cell) && editable
  const writer = useSqlWriter({
    of: cell.id,
    sql: cell.source,
    onWrite: (source) => actions.change({ source }),
  })
  return (
    <section
      id={`cell-${cell.id}`}
      aria-label={`${cellLabel(cell, engine)} cell ${label}`}
      onFocusCapture={actions.select}
      className={cn(
        'scroll-mt-4 overflow-hidden rounded-xl border bg-card',
        selected
          ? 'border-primary shadow-[0_0_0_3px_var(--primary-soft)]'
          : 'border-border',
      )}
    >
      <header className="flex min-h-10 flex-wrap items-center gap-x-2 gap-y-1 border-b border-line-soft py-1.5 pr-2 pl-3">
        <EngineBadge
          cell={cell}
          label={label}
          editable={editable}
          onChange={actions.change}
        />
        <NameField
          cell={cell}
          index={index}
          readOnly={!editable}
          onChange={(name) => actions.change({ name })}
        />
        <CellBadges stale={!!staleFrom} edited={!!edited && !running} />
        <span className="ml-auto" />
        <RunStatus state={state} />
        <RunButton
          label={label}
          canRun={canRun}
          blocked={runBlocked}
          running={running}
          onRun={actions.run}
        />
        <CellMenu {...props} />
      </header>
      <CellSource
        props={props}
        label={label}
        writer={written ? writer : undefined}
      />
      {staleFrom ? (
        <StaleNote
          from={staleFrom}
          disabled={!canRun || running}
          onRun={actions.run}
        />
      ) : null}
      <CellResults
        cell={cell}
        state={state}
        writer={written ? writer : undefined}
      />
    </section>
  )
}

export function NotebookCellView(props: CellProps) {
  return props.cell.kind === 'markdown' ? (
    <TextCell {...props} />
  ) : (
    <CodeCell {...props} />
  )
}
