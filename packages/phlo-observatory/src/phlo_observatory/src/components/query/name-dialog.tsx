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

export function NameDialog({
  name,
  open,
  onClose,
  onSave,
}: {
  name: string
  open: boolean
  onClose: () => void
  onSave: (name: string) => void
}) {
  const [typed, setTyped] = React.useState(name)
  React.useEffect(() => {
    if (open) setTyped(name)
  }, [open, name])
  const said = typed.trim()
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-w-[440px]">
        <DialogHeader>
          <DialogTitle>Save this query</DialogTitle>
          <DialogDescription>
            It is listed below the tables, for everyone who can ask questions
            here.
          </DialogDescription>
        </DialogHeader>
        <form
          onSubmit={(event) => {
            event.preventDefault()
            if (!said) return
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
          </DialogBody>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={!said}>
              Save
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
