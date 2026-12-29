/** Someone marks the values on a workbook, and sees beside it the tables that this gives. */
import * as React from 'react'
import { useBlocker } from '@tanstack/react-router'
import { PanelRightIcon, Undo2Icon } from 'lucide-react'
import { lookAtWorkbook } from '@/lib/data/api/workbooks'
import { counted, errorWords } from '@/lib/words'
import { PageHeader } from '@/components/phlo/page'
import { Button } from '@/components/ui/button'
import { Notice, Said } from '@/components/ui/notice'
import { SidePanel } from '@/components/ui/side'
import { Block, ListPad } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import { LayoutFrame } from './layout-frame'
import { WorkbookProblems, cellWords, markOf, typeWords } from './workbook-look'
import type { EditorHandle, EditorState } from './layout-frame'
import type { WorkbookLook, WorkbookRows } from '@/lib/data/api/workbooks'
import type { Env } from '@/lib/data/types'

/** Says which kind of the form a workbook is. phlo fills it in, so nobody marks it. */
const versionColumn = 'stencil_version'

const pause = 500

type Seen = {
  /** What the layout said when it was looked at. */
  text: string
  look: WorkbookLook | null
  refused: string | null
}

/** Reads the workbook with what the layout says, a moment after it changed. */
function useLook(env: Env, name: string, workbook: File, text: string | null) {
  const [seen, setSeen] = React.useState<Seen | null>(null)
  React.useEffect(() => {
    if (text === null) return
    let current = true
    const timer = window.setTimeout(() => {
      const data = new FormData()
      data.set('env', env)
      data.set('layout', name)
      data.set('text', text)
      data.set('file', workbook)
      lookAtWorkbook({ data }).then(
        (answer) => {
          if (current)
            setSeen({
              text,
              look: answer.state === 'ok' ? answer.data : null,
              refused: answer.state === 'refused' ? answer.message : null,
            })
        },
        (reason: unknown) => {
          if (current)
            setSeen({ text, look: null, refused: errorWords(reason) })
        },
      )
    }, pause)
    return () => {
      current = false
      window.clearTimeout(timer)
    }
  }, [env, name, workbook, text])
  return seen
}

export type Draft = {
  text: string | null
  /** Somebody changed what it said at first. */
  changed: boolean
  /** The workbook fits what the layout says now, and gives rows. */
  fits: boolean
  /** How many tables it gives then. */
  tables: number
}

/** What the layout gives as it is now, once phlo has read the workbook with it. */
function given(seen: Seen | null, text: string | null) {
  const tables = seen?.look?.tables.length ?? 0
  const fits = seen?.text === text && tables > 0 && !seen?.look?.problems.length
  return { fits, tables: fits ? tables : 0 }
}

type Picked = EditorState['selected']

/** One table that the layout gives: its columns, and what the first row holds. */
function Reads({
  table,
  picked,
  onShow,
}: {
  table: WorkbookRows
  /** The name of the column that is open on the sheet. */
  picked: string | null
  onShow: (column: string) => void
}) {
  const [first] = table.rows
  type Row = { name: string; type: string; value: React.ReactNode }
  const rows = table.columns
    .map(({ name, type }, index): Row => ({
      name,
      type: typeWords[type] ?? type,
      value: cellWords(first?.[index] ?? null),
    }))
    .filter(({ name }) => name !== versionColumn)
  return (
    <DataTable
      frameless
      label={`What ${table.table} gets`}
      rowKey={({ name }) => name}
      isSelected={({ name }) => name === picked}
      columns={[
        {
          key: 'name',
          head: 'Column',
          kind: 'code',
          width: '126px',
          heads: true,
          title: ({ name }) => name,
          cell: ({ name }) => (
            <RowButton
              aria-pressed={name === picked}
              onClick={() => onShow(name)}
            >
              {name}
            </RowButton>
          ),
        },
        {
          key: 'type',
          head: 'Read as',
          width: '110px',
          className: 'text-muted-foreground',
          cell: ({ type }) => type,
        },
        {
          key: 'value',
          head: <span className="block text-right">First row</span>,
          width: '100px',
          className: 'text-right',
          cell: ({ value }) => value ?? <span className="text-faint">–</span>,
        },
      ]}
      rows={rows}
    />
  )
}

/** Everything that the layout gives as it is now, or what stands in the way. */
function Panel({
  name,
  seen,
  kind,
  picked,
  onShow,
}: {
  name: string
  seen: Seen | null
  /** The kind of the form that the sheet shows. */
  kind: string | undefined
  picked: Picked
  onShow: (mark: string, column?: string) => void
}) {
  const problems = seen?.look?.problems ?? []
  const tables = seen?.look?.tables ?? []
  if (!seen)
    return (
      <ListPad>
        <Said>Reading the workbook…</Said>
      </ListPad>
    )
  if (seen.refused)
    return (
      <ListPad>
        <Notice tone="warn">{seen.refused}</Notice>
      </ListPad>
    )
  if (problems.length)
    return (
      <WorkbookProblems
        problems={problems}
        onPick={(place) => onShow(markOf(place))}
      />
    )
  const read = seen.look
  const other = kind && read?.version && read.version !== kind
  const blocks = tables.map((table) => {
    const values = table.table === name
    const mark = table.table.slice(name.length + 1)
    return (
      <Block
        key={table.table}
        flush
        title={<span className="font-mono">{table.table}</span>}
        aside={
          values ? '1 row for each workbook' : counted(table.row_count, 'row')
        }
      >
        <Reads
          table={table}
          picked={
            values
              ? (picked?.name ?? null)
              : picked?.name === mark
                ? picked.column
                : null
          }
          onShow={(column) => (values ? onShow(column) : onShow(mark, column))}
        />
      </Block>
    )
  })
  return (
    <>
      {other ? (
        <ListPad className="border-b border-line">
          <Said>
            The sheet shows the kind “{kind}”. What follows is from{' '}
            {read.filename}, which is the kind “{read.version}”.
          </Said>
        </ListPad>
      ) : null}
      {blocks}
    </>
  )
}

/** What someone can do with the sheet, which is in a frame of its own. */
function SheetButtons({
  editor,
  state,
  beside,
  onBeside,
}: {
  editor: React.RefObject<EditorHandle | null>
  state: EditorState | null
  /** The panel is open. */
  beside: boolean
  onBeside: (open: boolean) => void
}) {
  const advanced = state?.advanced ?? false
  return (
    <>
      <Button
        variant="ghost"
        disabled={!state?.canUndo}
        onClick={() => editor.current?.undo()}
      >
        <Undo2Icon /> Undo
      </Button>
      <Button
        variant="ghost"
        disabled={state === null}
        aria-pressed={advanced}
        onClick={() => editor.current?.advanced(!advanced)}
      >
        Advanced
      </Button>
      {advanced ? null : (
        <Button
          variant="ghost"
          size="icon"
          aria-label="What phlo reads"
          title={beside ? 'Hide what phlo reads' : 'Show what phlo reads'}
          aria-pressed={beside}
          onClick={() => onBeside(!beside)}
        >
          <PanelRightIcon />
        </Button>
      )}
    </>
  )
}

export function LayoutDraft({
  env,
  name,
  workbook,
  start,
  saved,
  header,
  actions,
  above,
}: {
  env: Env
  /** The name of the layout, which its tables begin with. */
  name: string
  workbook: File
  start?: string
  /** Read when someone leaves, who is asked first while something is not saved. */
  saved: React.RefObject<boolean>
  header: Omit<React.ComponentProps<typeof PageHeader>, 'actions'>
  /** What to do with the layout, after the buttons for the sheet. */
  actions: (draft: Draft) => React.ReactNode
  /** What stands in the panel, above what the layout gives. */
  above?: React.ReactNode
}) {
  const editor = React.useRef<EditorHandle>(null)
  const [text, setText] = React.useState<string | null>(null)
  const [kind, setKind] = React.useState<string>()
  const [state, setState] = React.useState<EditorState | null>(null)
  const [beside, setBeside] = React.useState(true)
  const first = React.useRef<string>(undefined)
  // The one on the sheet, which someone can change to mark another kind of the form.
  const [own, setOwn] = React.useState<File | null>(null)
  const seen = useLook(env, name, own ?? workbook, text)
  // The first message only says that the workbook is open.
  const [changed, setChanged] = React.useState(false)
  const unsaved = () => changed && !saved.current
  useBlocker({
    shouldBlockFn: () =>
      unsaved() &&
      !window.confirm('Leave this page? What you marked is not saved.'),
    enableBeforeUnload: unsaved,
  })
  const advanced = state?.advanced ?? false
  return (
    <>
      <PageHeader
        {...header}
        meta={own ? `On ${own.name}` : header.meta}
        actions={
          <>
            <SheetButtons
              editor={editor}
              state={state}
              beside={beside}
              onBeside={setBeside}
            />
            {actions({ text, changed, ...given(seen, text) })}
          </>
        }
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto @two/page:flex-row @two/page:overflow-hidden">
        <LayoutFrame
          ref={editor}
          name={name}
          workbook={workbook}
          start={start}
          onState={setState}
          onWorkbook={setOwn}
          onChange={(next, shown) => {
            first.current ??= next
            setText(next)
            setKind(shown)
            if (next !== first.current) setChanged(true)
          }}
        />
        {beside && !advanced ? (
          <SidePanel
            name="workbook-layout"
            usual={340}
            aria-label="What phlo reads"
            className="gap-0 p-0 @two/page:px-0"
          >
            {above ? (
              <ListPad className="border-b border-line">{above}</ListPad>
            ) : null}
            {own ? (
              <ListPad className="border-b border-line">
                <Said>
                  The sheet shows {own.name}. It is only here to mark the new
                  kind, so add it on the page of the form after you save.
                </Said>
              </ListPad>
            ) : null}
            <Panel
              name={name}
              seen={seen}
              kind={kind}
              picked={state?.selected ?? null}
              onShow={(mark, column) => editor.current?.show(mark, column)}
            />
          </SidePanel>
        ) : null}
      </div>
    </>
  )
}
