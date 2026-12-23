/** Puts tables on someone's own lists, and renames or deletes a list. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { ListPlusIcon } from 'lucide-react'
import {
  deleteTableList,
  getTableLists,
  saveTableList,
} from '@/lib/data/api/tables'
import { tableName } from '@/lib/words'
import { Button } from '@/components/ui/button'
import { CheckLine } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import type { TableList } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

const said = (error: unknown) =>
  error instanceof Error ? error.message : 'It could not be saved.'

/** One change at a time, with what went wrong. */
function useChange() {
  const router = useRouter()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string>()
  const change = async (work: () => Promise<unknown>) => {
    setBusy(true)
    setError(undefined)
    try {
      await work()
      await router.invalidate()
      return true
    } catch (caught) {
      setError(said(caught))
      return false
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, change }
}

function Problem({ children }: { children?: string }) {
  return children ? (
    <p role="alert" className="m-0 text-[13px] text-bad-text">
      {children}
    </p>
  ) : null
}

function Lists({ env, asset }: { env: Env; asset: string }) {
  const [lists, setLists] = React.useState<Array<TableList> | null>()
  const [name, setName] = React.useState('')
  const { busy, error, change } = useChange()
  React.useEffect(() => {
    let active = true
    void getTableLists({ data: { env } })
      .catch(() => null)
      .then((found) => active && setLists(found))
    return () => {
      active = false
    }
  }, [env])
  const keep = (list: { id?: string; name: string; tables: Array<string> }) =>
    change(async () => {
      const kept = await saveTableList({ data: { env, ...list } })
      setLists((all) =>
        [...(all ?? []).filter(({ id }) => id !== kept.id), kept].sort((a, b) =>
          a.name.localeCompare(b.name),
        ),
      )
    })
  if (lists === undefined)
    return (
      <p role="status" className="m-0 text-[13px] text-text-3">
        Reading your lists…
      </p>
    )
  if (lists === null) return <Problem>Your lists could not be read.</Problem>
  return (
    <>
      {lists.map((list) => (
        <CheckLine
          key={list.id}
          checked={list.tables.includes(asset)}
          disabled={busy}
          onCheckedChange={(on) =>
            void keep({
              ...list,
              tables: on
                ? [...list.tables, asset]
                : list.tables.filter((table) => table !== asset),
            })
          }
        >
          {list.name}
        </CheckLine>
      ))}
      <form
        className="flex gap-2"
        onSubmit={(event) => {
          event.preventDefault()
          void keep({ name, tables: [asset] }).then((done) => {
            if (done) setName('')
          })
        }}
      >
        <Input
          aria-label="Name of a new list"
          placeholder={lists.length ? 'Another list' : 'Month end'}
          value={name}
          maxLength={80}
          onChange={(event) => setName(event.target.value)}
        />
        <Button
          type="submit"
          variant="outline"
          className="h-9"
          disabled={busy || !name.trim()}
        >
          Make a list
        </Button>
      </form>
      <Problem>{error}</Problem>
    </>
  )
}

/** Opens the lists a table is on. */
export function ListButton({
  env,
  asset,
  compact = false,
}: {
  env: Env
  asset: string
  compact?: boolean
}) {
  const [open, setOpen] = React.useState(false)
  const label = compact ? `Put ${tableName(asset)} on a list` : 'Add to a list'
  return (
    <>
      <Button
        variant={compact ? 'ghost' : 'outline'}
        size={compact ? 'icon-sm' : 'default'}
        aria-label={compact ? label : undefined}
        title={compact ? label : undefined}
        onClick={() => setOpen(true)}
      >
        <ListPlusIcon />
        {compact ? null : label}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-[420px]">
          <DialogHeader>
            <DialogTitle className="text-sm font-medium">
              Your lists
            </DialogTitle>
            <DialogDescription>
              Which ones <span className="font-mono">{tableName(asset)}</span>{' '}
              is on. Only you see them.
            </DialogDescription>
          </DialogHeader>
          <DialogBody className="flex flex-col gap-3.5">
            <Lists env={env} asset={asset} />
          </DialogBody>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** Renames or deletes the list someone is looking at. */
export function ListActions({
  env,
  list,
  onDeleted,
}: {
  env: Env
  list: TableList
  onDeleted: () => void
}) {
  const [open, setOpen] = React.useState(false)
  const [name, setName] = React.useState(list.name)
  const { busy, error, change } = useChange()
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        Change this list
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-[420px]">
          <form
            onSubmit={(event) => {
              event.preventDefault()
              void change(() =>
                saveTableList({ data: { env, ...list, name } }),
              ).then((done) => done && setOpen(false))
            }}
          >
            <DialogHeader>
              <DialogTitle className="text-sm font-medium">
                {list.name}
              </DialogTitle>
              <DialogDescription>
                Deleting a list leaves its tables as they are.
              </DialogDescription>
            </DialogHeader>
            <DialogBody className="flex flex-col gap-3.5">
              <Input
                aria-label="Name of the list"
                value={name}
                maxLength={80}
                onChange={(event) => setName(event.target.value)}
              />
              <Problem>{error}</Problem>
            </DialogBody>
            <DialogFooter>
              <Button
                variant="destructive"
                className="mr-auto"
                disabled={busy}
                onClick={() =>
                  void change(async () => {
                    await deleteTableList({ data: { env, id: list.id } })
                    onDeleted()
                  })
                }
              >
                Delete the list
              </Button>
              <Button type="submit" disabled={busy || !name.trim()}>
                Save the name
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  )
}
