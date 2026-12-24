/** Finds one table among all of them, as someone types. */
import * as React from 'react'
import { useQuery } from '@tanstack/react-query'
import { getTables } from '@/lib/data/api/tables'
import { useOwnQueryClient } from '@/lib/use-query-client'
import { tableName, teamName } from '@/lib/words'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Button } from '@/components/ui/button'
import type { ListedTable } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

/** What someone typed, once they stop typing. */
function useSettled(text: string, wait = 200) {
  const [settled, setSettled] = React.useState(text)
  React.useEffect(() => {
    const timer = window.setTimeout(() => setSettled(text), wait)
    return () => window.clearTimeout(timer)
  }, [text, wait])
  return settled
}

function Option({
  id,
  table,
  on,
  onPick,
}: {
  id: string
  table: ListedTable
  on: boolean
  onPick: () => void
}) {
  return (
    <Button
      variant="item"
      id={id}
      role="option"
      aria-selected={on}
      tabIndex={-1}
      onMouseDown={(event) => event.preventDefault()}
      onClick={onPick}
      className="gap-3"
    >
      <span className="min-w-0 flex-1 truncate font-mono text-[12.5px]">
        {tableName(table.asset_id)}
      </span>
      <span className="shrink-0 text-[12.5px] text-muted-foreground">
        {table.kind === 'file' ? 'Exported file' : teamName(table.team)}
      </span>
    </Button>
  )
}

export function TablePicker({
  env,
  placeholder,
  onPick,
}: {
  env: Env
  placeholder: string
  onPick: (asset: string) => void
}) {
  const [text, setText] = React.useState('')
  const [open, setOpen] = React.useState(false)
  const [active, setActive] = React.useState(0)
  const listId = React.useId()
  const q = useSettled(text.trim())
  const found = useQuery(
    {
      queryKey: ['tables', env, q],
      queryFn: () => getTables({ data: { env, q, limit: 8 } }),
      enabled: open && q.length > 0,
      placeholderData: (previous) => previous,
    },
    useOwnQueryClient(),
  )
  const items = q ? (found.data?.items ?? []) : []
  const pick = (table?: ListedTable) => {
    if (!table) return
    onPick(table.asset_id)
    setText('')
    setOpen(false)
  }
  const moves: Record<string, () => void> = {
    ArrowDown: () => setActive((at) => Math.min(at + 1, items.length - 1)),
    ArrowUp: () => setActive((at) => Math.max(at - 1, 0)),
    Enter: () => pick(items[active]),
    Escape: () => setOpen(false),
  }
  const shown = open && q.length > 0
  return (
    <div className="relative w-full max-w-[340px]">
      <Input
        type="search"
        role="combobox"
        aria-expanded={shown}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={
          shown && items.length ? `${listId}-${active}` : undefined
        }
        aria-label={placeholder}
        placeholder={placeholder}
        value={text}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onChange={(event) => {
          setText(event.target.value)
          setActive(0)
          setOpen(true)
        }}
        onKeyDown={(event) => {
          const move = moves[event.key]
          if (!move || !shown) return
          event.preventDefault()
          move()
        }}
      />
      {shown ? (
        <div
          id={listId}
          role="listbox"
          aria-label="Tables found"
          className="absolute top-full right-0 left-0 z-20 mt-1.5 rounded-xl border border-border-card bg-popover p-1.5 shadow-dialog"
        >
          {items.map((table, index) => (
            <Option
              key={table.asset_id}
              id={`${listId}-${index}`}
              table={table}
              on={index === active}
              onPick={() => pick(table)}
            />
          ))}
          {items.length ? null : (
            <Said tone="info" className="px-2.5 py-2">
              {found.isError
                ? found.error.message
                : found.isFetching || q !== text.trim()
                  ? 'Looking…'
                  : 'No table matches.'}
            </Said>
          )}
        </div>
      ) : null}
    </div>
  )
}
