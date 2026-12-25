/** Asks before a saved query goes, and says for whom. */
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
  shared,
  open,
  onClose,
  onDelete,
}: {
  name: string
  /** Everyone here has it. */
  shared: boolean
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
            {shared
              ? 'It goes for everyone in the workspace, and nothing brings it back.'
              : 'Only you have it, and nothing brings it back.'}{' '}
            The tables it reads stay as they are.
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
