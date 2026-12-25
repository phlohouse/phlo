/** Asks what to call a query, before it is saved or when it gets another name. */
import * as React from 'react'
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
import { Segmented } from '@/components/ui/toggle-group'
import type { SavedScope, SavingRights } from '@/lib/data/api/query'

const reasons = {
  name: {
    title: 'Save this query',
    about: 'It is listed below the tables.',
    action: 'Save',
  },
  copy: {
    title: 'Save it as a new query',
    about: 'The query it came from stays as it was.',
    action: 'Save',
  },
  rename: {
    title: 'Give this query another name',
    about: 'Its SQL stays as it was saved.',
    action: 'Rename it',
  },
}
const whose = [
  { value: 'user', label: 'Only you' },
  { value: 'workspace', label: 'Everyone in the workspace' },
] as const
export type Naming = keyof typeof reasons

export function NameDialog({
  why,
  name,
  now,
  saving,
  taken,
  open,
  onClose,
  onSave,
}: {
  why: Naming
  name: string
  /** Who has the query that gets another name. */
  now?: SavedScope
  saving: SavingRights
  /** Whether another query for the same people has the name. */
  taken: (name: string, scope: SavedScope) => boolean
  open: boolean
  onClose: () => void
  onSave: (name: string, scope: SavedScope) => void
}) {
  const [typed, setTyped] = React.useState(name)
  const [picked, setPicked] = React.useState<SavedScope>('user')
  React.useEffect(() => {
    if (!open) return
    setTyped(name)
    setPicked('user')
  }, [open, name])
  const scope =
    why === 'rename' && now ? now : saving.personal ? picked : 'workspace'
  const said = typed.trim()
  const { title, about, action } = reasons[why]
  const isTaken = taken(said, scope)
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-w-[440px]">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{about}</DialogDescription>
        </DialogHeader>
        <form
          onSubmit={(event) => {
            event.preventDefault()
            if (!said || isTaken) return
            onSave(said, scope)
            onClose()
          }}
        >
          <DialogBody>
            <Labelled label="Its name">
              <Input
                aria-label="Its name"
                value={typed}
                maxLength={120}
                onChange={(event) => setTyped(event.target.value)}
              />
            </Labelled>
            {why !== 'rename' && saving.personal ? (
              <div className="mt-3 flex flex-col items-start gap-1.5 text-[13px]">
                <span>Who can see it</span>
                {saving.canShare ? (
                  <Segmented
                    aria-label="Who can see it"
                    value={picked}
                    onValueChange={setPicked}
                    options={whose}
                  />
                ) : (
                  <Said>
                    Only you. Your role can’t save queries for the workspace.
                  </Said>
                )}
              </div>
            ) : null}
            {isTaken ? (
              <Said tone="bad" className="mt-1.5">
                {scope === 'user'
                  ? 'You have a saved query with this name already.'
                  : 'The workspace has a saved query with this name already.'}
              </Said>
            ) : null}
          </DialogBody>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={!said || isTaken}>
              {action}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
