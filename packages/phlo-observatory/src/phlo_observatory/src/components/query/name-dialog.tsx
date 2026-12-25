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

const everyone =
  'It is listed below the tables, for everyone who can ask questions here.'
const reasons = {
  name: { title: 'Save this query', about: everyone, action: 'Save' },
  copy: {
    title: 'Save it as a new query',
    about: `The query it came from stays as it was. ${everyone}`,
    action: 'Save',
  },
  rename: {
    title: 'Give this query another name',
    about: 'Everyone sees the new name. Its SQL stays as it was saved.',
    action: 'Rename it',
  },
}
export type Naming = keyof typeof reasons

export function NameDialog({
  why,
  name,
  taken,
  open,
  onClose,
  onSave,
}: {
  why: Naming
  name: string
  /** The names of the other saved queries. */
  taken: Array<string>
  open: boolean
  onClose: () => void
  onSave: (name: string) => void
}) {
  const [typed, setTyped] = React.useState(name)
  React.useEffect(() => {
    if (open) setTyped(name)
  }, [open, name])
  const said = typed.trim()
  const { title, about, action } = reasons[why]
  const isTaken = taken.some(
    (other) => other.toLowerCase() === said.toLowerCase(),
  )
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
            onSave(said)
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
            {isTaken ? (
              <Said tone="bad" className="mt-1.5">
                There is a saved query with this name already.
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
