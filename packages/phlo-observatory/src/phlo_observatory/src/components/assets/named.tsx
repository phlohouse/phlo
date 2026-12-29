/** One thing that people say about a table in a word or two, and the way to say it there. */
import * as React from 'react'
import { PencilIcon } from 'lucide-react'
import { SayDialog } from '@/components/assets/say-form'
import { Button } from '@/components/ui/button'

export function Named({
  what,
  name,
  value,
  missing,
  choose,
  canChange,
  form,
}: {
  /** "owner", which the button names together with what it is about. */
  what: string
  name: string
  value: React.ReactNode
  /** Said while there is none, and the button to say one. */
  missing: React.ReactNode
  choose: string
  canChange: boolean
  form: (onClose: () => void) => React.ReactNode
}) {
  const [open, setOpen] = React.useState(false)
  const onClose = () => setOpen(false)
  return (
    <span className="inline-flex max-w-full flex-wrap items-center gap-x-2">
      {value ?? missing}
      {!canChange ? null : value ? (
        <Button
          size="icon-xs"
          variant="ghost"
          className="-my-1"
          aria-label={`Change the ${what} of ${name}`}
          onClick={() => setOpen(true)}
        >
          <PencilIcon />
        </Button>
      ) : (
        <Button
          variant="link"
          className="text-[length:inherit]"
          onClick={() => setOpen(true)}
        >
          {choose}
        </Button>
      )}
      <SayDialog open={open} onClose={onClose}>
        {form(onClose)}
      </SayDialog>
    </span>
  )
}
