/** Makes a query a model of the project, so that its answer is kept as a table. */
import * as React from 'react'
import { useNavigate } from '@tanstack/react-router'
import { startModel } from '@/lib/data/api/changes'
import { tableStem } from '@/lib/models'
import { errorWords } from '@/lib/words'
import { WhichChange, useInto } from '@/components/changes/which-change'
import { ActionButton } from '@/components/phlo/action-button'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Labelled } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'

export type TableQuery = {
  title: string
  sql: string
  /** Where it was written, for whoever reads the model later. */
  origin?: string
  /** The table is there already, and nothing updates it. */
  exists?: boolean
}

function Form({
  env,
  query,
  onClose,
}: {
  env: string
  query: TableQuery
  onClose: () => void
}) {
  const navigate = useNavigate()
  const into = useInto(env)
  const [name, setName] = React.useState(tableStem(query.title))
  const [note, setNote] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const problem = /^[a-z_][a-z0-9_]{0,63}$/.test(name)
    ? null
    : 'Use small letters, numbers and "_" in the name.'
  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      const { id } = await startModel({
        data: {
          env,
          name,
          note,
          sql: query.sql,
          origin: query.origin,
          into: into.into,
        },
      })
      into.pick(null)
      onClose()
      await navigate({
        to: '/changes/$changeId',
        params: { changeId: id },
        search: { env, model: name },
      })
    } catch (reason) {
      setError(errorWords(reason))
      setBusy(false)
    }
  }
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        if (!problem) void submit()
      }}
    >
      <DialogBody className="flex flex-col gap-3">
        <Labelled label="The table’s name">
          <Input
            aria-label="The table’s name"
            className="font-mono text-[12.5px]"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </Labelled>
        <Labelled label="What is it for?">
          <Input
            aria-label="What is it for?"
            placeholder="Late orders per country, for the weekly report"
            value={note}
            maxLength={200}
            onChange={(event) => setNote(event.target.value)}
          />
        </Labelled>
        {into.open.length ? (
          <Labelled label="Which change does it go in?">
            <WhichChange into={into} />
          </Labelled>
        ) : null}
        <Said tone="bad">{problem ?? error}</Said>
      </DialogBody>
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <ActionButton
          operation="v1_change_new_model"
          type="submit"
          disabled={busy || problem !== null}
        >
          {busy ? 'Writing it…' : 'Next'}
        </ActionButton>
      </DialogFooter>
    </form>
  )
}

export function MakeTable({
  env,
  query,
  onClose,
}: {
  env: string
  /** The dialog is closed without one. */
  query: TableQuery | null
  onClose: () => void
}) {
  return (
    <Dialog open={query !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-[480px]">
        <DialogHeader>
          <DialogTitle>
            {query?.exists ? 'Make it a model' : 'Make it a table'}
          </DialogTitle>
          <DialogDescription>
            phlo keeps the answer as a table and builds it again when the tables
            it reads are updated. You can try it on a private copy before it
            goes live.
          </DialogDescription>
        </DialogHeader>
        {query ? <Form env={env} query={query} onClose={onClose} /> : null}
      </DialogContent>
    </Dialog>
  )
}
