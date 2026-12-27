/** Drafts of what tables and columns are, to look over, change and leave out before they are saved. */
import * as React from 'react'
import { PencilIcon, XIcon } from 'lucide-react'
import { counted } from '@/lib/words'
import { Button } from '@/components/ui/button'
import { Fold } from '@/components/ui/fold'
import { Textarea } from '@/components/ui/input'
import type { DescribedTable, OwnWords } from '@/lib/data/api/assistant'

type Draft = NonNullable<DescribedTable['description']>

const keyOf = (asset: string, column: string | null) =>
  JSON.stringify([asset, column])

/** What someone wrote in place of drafts. An empty text leaves one out. */
export function useOwnWords() {
  const [own, setOwn] = React.useState<Partial<Record<string, OwnWords>>>({})
  return {
    words: Object.values(own).filter((one) => one !== undefined),
    of: (asset: string, column: string | null) => own[keyOf(asset, column)],
    write: (word: OwnWords) =>
      setOwn((all) => ({ ...all, [keyOf(word.asset_id, word.column)]: word })),
    goBack: (asset: string, column: string | null) =>
      setOwn((all) => ({ ...all, [keyOf(asset, column)]: undefined })),
  }
}
type Own = ReturnType<typeof useOwnWords>

const draftsOf = (table: DescribedTable) => [
  ...(table.description ? [{ column: null, draft: table.description }] : []),
  ...table.columns.map((one) => ({ column: one.name, draft: one })),
]

/** How many would be saved. */
export const draftCount = (tables: Array<DescribedTable>, own: Own) =>
  tables.reduce((sum, table) => sum + draftsOf(table).length, 0) -
  own.words.filter(({ text }) => !text).length

export function DraftedWords({
  tables,
  own,
  open,
}: {
  tables: Array<DescribedTable>
  own: Own
  /** They can still be changed. */
  open: boolean
}) {
  const [onlyUnsure, setOnlyUnsure] = React.useState(false)
  const unsure = tables
    .map((table) => ({
      table,
      drafts: draftsOf(table).filter(({ draft }) => draft.unsure),
    }))
    .filter(({ drafts }) => drafts.length)
  const count = unsure.reduce((sum, { drafts }) => sum + drafts.length, 0)
  const filtered = open && onlyUnsure
  const shown = filtered
    ? unsure
    : tables.map((table) => ({ table, drafts: draftsOf(table) }))
  return (
    <>
      {open && count ? (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-line px-3 py-1.5">
          <span className="min-w-0 flex-1 text-warn-ink">
            {counted(count, 'draft')} to check
          </span>
          <Button
            size="xs"
            variant="outline"
            aria-pressed={onlyUnsure}
            onClick={() => setOnlyUnsure(!onlyUnsure)}
          >
            {onlyUnsure ? 'Show all' : 'Show only those'}
          </Button>
        </div>
      ) : null}
      <div className="max-h-[60vh] overflow-y-auto">
        {shown.map(({ table, drafts }) => (
          <Fold
            // Opened again when the filter changes, whatever someone folded before.
            key={`${table.asset_id} ${filtered}`}
            open={filtered || tables.length === 1 || undefined}
            className="border-t border-line px-3 py-1"
            title={
              <span className="flex gap-2">
                <span className="min-w-0 flex-1 font-mono text-[12px]">
                  {table.table}
                </span>
                <span className="shrink-0 text-muted-foreground">
                  {drafts.length}
                </span>
              </span>
            }
          >
            <ul className="m-0 flex list-none flex-col gap-2 p-0 pb-1.5">
              {drafts.map(({ column, draft }) => (
                <OneDraft
                  key={column ?? ''}
                  asset={table.asset_id}
                  table={table.table}
                  column={column}
                  draft={draft}
                  own={own}
                  open={open}
                />
              ))}
            </ul>
          </Fold>
        ))}
      </div>
    </>
  )
}

function OneDraft({
  asset,
  table,
  column,
  draft,
  own,
  open,
}: {
  asset: string
  table: string
  column: string | null
  draft: Draft
  own: Own
  open: boolean
}) {
  const [writing, setWriting] = React.useState<string | null>(null)
  const text = own.of(asset, column)?.text ?? draft.text
  const name = column ?? table
  return (
    <li className="flex flex-col gap-0.5">
      <span className="flex min-h-6 items-center gap-1">
        <span
          className={
            column
              ? 'min-w-0 flex-1 font-mono text-[12px] [overflow-wrap:anywhere]'
              : 'min-w-0 flex-1 font-medium'
          }
        >
          {column ?? 'The table'}
        </span>
        {open && writing === null ? (
          <Actions
            name={name}
            leftOut={!text}
            onWrite={() => setWriting(text)}
            onLeaveOut={() => own.write({ asset_id: asset, column, text: '' })}
            onPutBack={() => own.goBack(asset, column)}
          />
        ) : null}
      </span>
      {writing !== null && open ? (
        <Writing
          name={name}
          text={writing}
          onWrite={setWriting}
          onOver={(keep) => {
            if (keep)
              own.write({ asset_id: asset, column, text: writing.trim() })
            setWriting(null)
          }}
        />
      ) : (
        <span className={text ? undefined : 'text-muted-foreground'}>
          {text || 'Left out'}
        </span>
      )}
      {text ? (
        <Beside draft={draft} asDrafted={open && text === draft.text} />
      ) : null}
    </li>
  )
}

/** What a draft is to be compared with. */
function Beside({ draft, asDrafted }: { draft: Draft; asDrafted: boolean }) {
  return (
    <>
      {draft.before ? (
        <span className="text-[12.5px] text-muted-foreground">
          It says now: {draft.before}
        </span>
      ) : null}
      {draft.unsure && asDrafted ? (
        <span className="text-[12.5px] text-warn-ink">
          Not sure. {draft.unsure}
        </span>
      ) : null}
    </>
  )
}

function Actions({
  name,
  leftOut,
  onWrite,
  onLeaveOut,
  onPutBack,
}: {
  name: string
  leftOut: boolean
  onWrite: () => void
  onLeaveOut: () => void
  onPutBack: () => void
}) {
  if (leftOut)
    return (
      <Button
        size="xs"
        variant="ghost"
        aria-label={`Put ${name} back`}
        onClick={onPutBack}
      >
        Put it back
      </Button>
    )
  return (
    <>
      <Button
        size="icon-xs"
        variant="ghost"
        aria-label={`Change the draft for ${name}`}
        onClick={onWrite}
      >
        <PencilIcon />
      </Button>
      <Button
        size="icon-xs"
        variant="ghost"
        aria-label={`Leave out ${name}`}
        onClick={onLeaveOut}
      >
        <XIcon />
      </Button>
    </>
  )
}

function Writing({
  name,
  text,
  onWrite,
  onOver,
}: {
  name: string
  text: string
  onWrite: (text: string) => void
  onOver: (keep: boolean) => void
}) {
  const field = React.useRef<HTMLTextAreaElement>(null)
  // Someone pressed the pencil, so they are about to write.
  React.useEffect(() => field.current?.focus(), [])
  return (
    <span className="flex flex-col gap-1.5">
      <Textarea
        ref={field}
        aria-label={`Description of ${name}`}
        rows={3}
        maxLength={2000}
        className="px-2.5 py-1.5 text-[13px]"
        value={text}
        onChange={(event) =>
          onWrite(event.target.value.replace(/\s*\n\s*/g, ' '))
        }
        onKeyDown={(event) => {
          if (event.key === 'Escape') {
            // Only this field closes, not the chat around it.
            event.stopPropagation()
            onOver(false)
          }
          if (event.key !== 'Enter' || event.nativeEvent.isComposing) return
          event.preventDefault()
          onOver(true)
        }}
      />
      <span className="flex gap-1.5">
        <Button size="xs" onClick={() => onOver(true)}>
          Keep
        </Button>
        <Button size="xs" variant="ghost" onClick={() => onOver(false)}>
          Cancel
        </Button>
      </span>
    </span>
  )
}
