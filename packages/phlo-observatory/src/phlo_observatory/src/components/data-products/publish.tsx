/** Publishes a data product with all its tables, after showing what each has and lacks. */
import * as React from 'react'
import { getPublishing, publishDataProduct } from '@/lib/data/api/data-products'
import { counted, tableName } from '@/lib/words'
import { FromATerminal } from '@/components/host/change-dialog'
import { ActionButton } from '@/components/phlo/action-button'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import type { MarkTone } from '@/components/ui/marks'
import type { Publishing } from '@/lib/data/api/data-products'

type State = Publishing['state']

const marks: Record<State, { says: string; tone: MarkTone }> = {
  published: { says: 'Published', tone: 'ok' },
  ready: { says: 'Ready', tone: 'ok' },
  review: { says: 'Waits for a review', tone: 'warn' },
  blocked: { says: 'Not ready', tone: 'bad' },
}

/** What happens to the whole, in one line. */
function says({ state, tables, review_required: review }: Publishing) {
  const lacking = tables.filter((table) => table.state === 'blocked').length
  if (state === 'blocked')
    return `${counted(lacking, 'table')} ${lacking === 1 ? 'lacks' : 'lack'} something, so ${tables.some((table) => table.state === 'published') ? 'only a part is published' : 'nothing is published yet'}.`
  if (state === 'review')
    return 'It is up for review. Somebody else has to approve it, and does that here.'
  if (state === 'published') return 'All of it is published.'
  return review
    ? 'This project asks for a review: one person puts the tables up for it, and somebody else publishes them here.'
    : 'Nothing stands in the way. Publishing gives nobody access to the tables.'
}

export function PublishButton({
  env,
  id,
  name,
  version = null,
  declared = false,
  onChanged,
}: {
  env: string
  id: string
  name: string
  /** The version that is on the page, of a data product made in Observatory. */
  version?: number | null
  declared?: boolean
  onChanged: () => void
}) {
  const [open, setOpen] = React.useState(false)
  return (
    <>
      <ActionButton
        operation="v1_data_product_publish"
        onClick={() => setOpen(true)}
      >
        Publish
      </ActionButton>
      {open ? (
        <PublishDialog
          {...{ env, id, name, version, declared, onChanged }}
          onClose={() => setOpen(false)}
        />
      ) : null}
    </>
  )
}

function PublishDialog({
  env,
  id,
  name,
  version,
  declared,
  onChanged,
  onClose,
}: Required<React.ComponentProps<typeof PublishButton>> & {
  onClose: () => void
}) {
  const [found, setFound] = React.useState<Publishing | null>(null)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState('')
  React.useEffect(() => {
    let here = true
    getPublishing({ data: { env, id, declared } }).then(
      (now) => here && setFound(now),
      (cause: unknown) => here && setError(why(cause)),
    )
    return () => {
      here = false
    }
  }, [env, id, declared])
  async function go() {
    setBusy(true)
    setError('')
    try {
      const done = await publishDataProduct({
        data: { env, id, declared, expected_version: version },
      })
      setFound(done)
      onChanged()
    } catch (cause) {
      setError(why(cause))
      // What stopped it, table by table. The reason above stands also where this fails.
      await getPublishing({ data: { env, id, declared } }).then(
        setFound,
        () => {},
      )
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(open) => open || busy || onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Publish {name}</DialogTitle>
        </DialogHeader>
        <DialogBody className="flex flex-col gap-3">
          {found ? (
            <>
              <p className="m-0 text-[13px]" role="status">
                {says(found)}
              </p>
              <ul
                aria-label="Its tables"
                className="m-0 list-none space-y-2 p-0"
              >
                {found.tables.map((table) => (
                  <Table key={table.table_id} table={table} />
                ))}
              </ul>
              {found.state === 'ready' ? (
                <FromATerminal
                  command={`phlo products publish ${id}`}
                  helperRuns
                  onRun={null}
                />
              ) : null}
            </>
          ) : error ? null : (
            <Said>Looking at its tables…</Said>
          )}
          {error ? <Said tone="bad">{error}</Said> : null}
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={onClose}>
            {found && found.state !== 'ready' ? 'Close' : 'Cancel'}
          </Button>
          {found?.state === 'ready' ? (
            <ActionButton
              operation="v1_data_product_publish"
              disabled={busy}
              onClick={() => void go()}
            >
              {busy ? 'Publishing…' : 'Publish it'}
            </ActionButton>
          ) : null}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

const why = (cause: unknown) =>
  cause instanceof Error ? cause.message : 'phlo could not publish it.'

function Table({
  table: { table_id: id, state, has, lacks },
}: {
  table: Publishing['tables'][number]
}) {
  const mark = marks[state]
  return (
    <li className="text-[13px]">
      <span className="flex min-w-0 items-center gap-2">
        <StateMark tone={mark.tone} />
        <code className="min-w-0 truncate text-[12.5px]">{tableName(id)}</code>
        <span className="ml-auto shrink-0 text-muted-foreground">
          {mark.says}
        </span>
      </span>
      <ul className="m-0 list-none space-y-0.5 p-0 pl-4 text-[12.5px]">
        {lacks.map((what) => (
          <li key={what}>
            <span aria-hidden>✗ </span>
            {what}
          </li>
        ))}
        {has.map((what) => (
          <li key={what} className="text-muted-foreground">
            <span aria-hidden>✓ </span>
            {what}
          </li>
        ))}
      </ul>
    </li>
  )
}
