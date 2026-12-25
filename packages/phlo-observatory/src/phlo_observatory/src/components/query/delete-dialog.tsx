/** Asks before a saved query goes, because everyone shares it. */
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

export function DeleteDialog({
  name,
  open,
  onClose,
  onDelete,
}: {
  name: string
  open: boolean
  onClose: () => void
  onDelete: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-w-[440px]">
        <DialogHeader>
          <DialogTitle>Delete “{name}”?</DialogTitle>
          <DialogDescription>
            It goes for everyone who can ask questions here, and nothing brings
            it back. The tables it reads stay as they are.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="destructive"
            onClick={() => {
              onDelete()
              onClose()
            }}
          >
            Delete it
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
