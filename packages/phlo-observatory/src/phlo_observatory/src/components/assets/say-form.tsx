/** The dialog in which someone says one thing about a table, in the place where it shows. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { errorWords } from '@/lib/words'
import { SavedNote } from '@/components/ask/wording'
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
import { Said } from '@/components/ui/notice'
import type { SavedWords } from '@/lib/data/api/assistant'

/** What is asked is asked anew each time it opens. */
export const SayDialog = ({
  open,
  onClose,
  wide = false,
  children,
}: {
  open: boolean
  onClose: () => void
  /** For more than a sentence or two. */
  wide?: boolean
  children: React.ReactNode
}) => (
  <Dialog open={open} onOpenChange={(now) => !now && onClose()}>
    <DialogContent className={wide ? 'max-w-[560px]' : 'max-w-[460px]'}>
      {children}
    </DialogContent>
  </Dialog>
)

export function SayForm({
  title,
  about,
  ready,
  save,
  verb = 'Save',
  doing = 'Saving…',
  off,
  onClose,
  children,
}: {
  title: string
  /** What it is about, such as the name of the table. */
  about: string
  /** Whether there is something new to save. */
  ready: boolean
  /** Null when it is saved at once, with no change to look at. */
  save: () => Promise<SavedWords | null>
  /** What the button does. */
  verb?: string
  /** What the button says meanwhile. */
  doing?: string
  /** The way to take back what is there. */
  off?: { label: string; save: () => Promise<SavedWords | null> }
  onClose: () => void
  children: React.ReactNode
}) {
  const router = useRouter()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [saved, setSaved] = React.useState<SavedWords | null>(null)
  async function run(work: () => Promise<SavedWords | null>) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const found = await work()
      await router.invalidate()
      if (!found || found.state === 'live') onClose()
      else setSaved(found)
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setBusy(false)
    }
  }
  return (
    <form
      className="flex min-h-0 flex-col"
      onSubmit={(event) => {
        event.preventDefault()
        // The dialog can be on a page that has a form of its own.
        event.stopPropagation()
        if (ready) void run(save)
      }}
    >
      <DialogHeader>
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription className="[overflow-wrap:anywhere]">
          {about}
        </DialogDescription>
      </DialogHeader>
      <DialogBody>
        {saved ? (
          <SavedNote saving={{ saved, error: null }} />
        ) : (
          <>
            {children}
            {error ? <Said tone="bad">{error}</Said> : null}
          </>
        )}
      </DialogBody>
      {saved ? null : (
        <DialogFooter>
          {off ? (
            <Button
              type="button"
              variant="ghost"
              className="mr-auto"
              disabled={busy}
              onClick={() => void run(off.save)}
            >
              {off.label}
            </Button>
          ) : null}
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={busy || !ready}>
            {busy ? doing : verb}
          </Button>
        </DialogFooter>
      )}
    </form>
  )
}
