/** Puts a query into a notebook, a new one or one that is there, and opens it. */
import * as React from 'react'
import { useNavigate } from '@tanstack/react-router'
import {
  getNotebook,
  listNotebooks,
  saveNotebook,
} from '@/lib/data/api/notebooks'
import { dirtyPaths } from '@/lib/notebook-tabs'
import { freeFile, notebookFileName, questionCells } from '@/lib/notebook'
import { errorWords } from '@/lib/words'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Labelled } from '@/components/ui/field'
import { Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

const fresh = ':new'

/** "Which customer has the most orders?" as a file: which-customer-has-the-most-orders */
export const fileStem = (title: string) =>
  title
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60)
    .replace(/-+$/, '') || 'questions'

type Query = { title: string; sql: string }

/** Puts the question and its SQL at the end. Says why when that was refused. */
async function add(env: string, path: string, query: Query, create: boolean) {
  const before = create ? null : await getNotebook({ data: { env, path } })
  const cells = before?.cells ?? []
  const saved = await saveNotebook({
    data: {
      env,
      path,
      cells: [...cells, ...questionCells(cells, query)],
      packages: before?.packages ?? [],
      role: before?.role ?? null,
      expected_digest: before?.digest ?? null,
    },
  })
  if (saved.state === 'saved') return null
  return saved.state === 'invalid'
    ? saved.message
    : 'Someone changed that notebook just now. Try again.'
}

function Form({
  env,
  query,
  onClose,
}: {
  env: string
  query: Query
  onClose: () => void
}) {
  const navigate = useNavigate()
  const [paths, setPaths] = React.useState<Array<string> | null>(null)
  const [where, setWhere] = React.useState(fresh)
  const [name, setName] = React.useState(fileStem(query.title))
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  React.useEffect(() => {
    let wanted = true
    listNotebooks({ data: { env } }).then(
      (found) => {
        if (!wanted) return
        setPaths(found)
        setName((typed) => freeFile(found, typed))
      },
      (reason) => {
        if (!wanted) return
        setPaths([])
        setError(errorWords(reason))
      },
    )
    return () => {
      wanted = false
    }
  }, [env])
  const path = where === fresh ? notebookFileName(name.trim()) : where
  const problem = !path
    ? 'Use letters, numbers, "-" and "_" in the name.'
    : where === fresh
      ? paths?.includes(path)
        ? 'There is a notebook with that name already.'
        : null
      : dirtyPaths(env).includes(where)
        ? 'You have changes there that are not saved. Save that notebook first.'
        : null
  const submit = async () => {
    if (!path || problem) return
    setBusy(true)
    setError(null)
    try {
      const refused = await add(env, path, query, where === fresh)
      if (refused) {
        setError(refused)
        setBusy(false)
        return
      }
      onClose()
      await navigate({ to: '/notebooks', search: { env, path } })
    } catch (reason) {
      setError(errorWords(reason))
      setBusy(false)
    }
  }
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        void submit()
      }}
    >
      <DialogBody className="flex flex-col gap-3">
        <Labelled label="Where">
          <Select
            aria-label="Where"
            value={where}
            onValueChange={setWhere}
            disabled={!paths}
            options={[
              { value: fresh, label: 'A new notebook' },
              ...(paths ?? []).map((value) => ({ value, label: value })),
            ]}
          />
        </Labelled>
        {where === fresh ? (
          <Labelled label="Its name">
            <Input
              aria-label="Its name"
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </Labelled>
        ) : null}
        <Said tone="bad">{problem ?? error}</Said>
      </DialogBody>
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" disabled={busy || !paths || problem !== null}>
          {busy ? 'Adding…' : 'Add it'}
        </Button>
      </DialogFooter>
    </form>
  )
}

export function AddToNotebook({
  env,
  query,
  onClose,
}: {
  env: string
  /** What to add. The dialog is closed without one. */
  query: Query | null
  onClose: () => void
}) {
  return (
    <Dialog open={query !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-[460px]">
        <DialogHeader>
          <DialogTitle>Add to a notebook</DialogTitle>
          <DialogDescription>
            It keeps the question with its answer, and room for your notes and
            charts below it.
          </DialogDescription>
        </DialogHeader>
        {query ? <Form env={env} query={query} onClose={onClose} /> : null}
      </DialogContent>
    </Dialog>
  )
}
