/** Turns tables off and on, and says what that means where one is off. */
import * as React from 'react'
import { PowerIcon } from 'lucide-react'
import { saveTurnedOff } from '@/lib/data/api/assistant'
import { are, counted, listed, tableName } from '@/lib/words'
import { SayDialog, SayForm } from '@/components/assets/say-form'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button } from '@/components/ui/button'
import { Notice, Said } from '@/components/ui/notice'
import type { MapTable } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

/** Some tables by their id, or a job with everything in it. */
type What = { asset_ids: Array<string> } | { job_id: string }
type Asked = {
  env: Env
  what: What
  /** What people call it, such as the name of the table. */
  name: string
  /** Whether it is off now, and so goes on. */
  off: boolean
  /** How many tables and files a job updates. */
  updates?: number
  /** Files that are sent out are made anew, and not loaded. */
  file?: boolean
  /** After it is done, before the page is read again. */
  onDone?: () => void
}

export const useMayTurnOff = () =>
  useActionPermission('v1_turned_off_save').allowed

export const TurnOffDialog = ({
  open,
  onClose,
  ...asked
}: Asked & { open: boolean; onClose: () => void }) => (
  <SayDialog open={open} onClose={onClose}>
    <TurnOffForm {...asked} onClose={onClose} />
  </SayDialog>
)

function TurnOffForm({
  env,
  what,
  name,
  off,
  file,
  updates = 0,
  onDone,
  onClose,
}: Asked & { onClose: () => void }) {
  const job = 'job_id' in what
  return (
    <SayForm
      title={
        off
          ? 'Turn it on again?'
          : job
            ? 'Turn this job off?'
            : `Turn this ${file ? 'file' : 'table'} off?`
      }
      about={name}
      ready
      verb={off ? 'Turn on' : 'Turn off'}
      save={async () => {
        const saved = await saveTurnedOff({
          data: { env, ...what, turned_off: !off },
        })
        if (saved.state === 'live') onDone?.()
        return saved
      }}
      onClose={onClose}
    >
      {off ? (
        <p className="m-0 text-[13px] text-text-2">
          Its schedule goes on from the next time. If it loads a day at a time,
          that run also loads the last days it missed.
        </p>
      ) : (
        <ul className="m-0 flex list-disc flex-col gap-1 pl-4 text-[13px] text-text-2">
          <li>
            {job
              ? `Nothing runs what it updates any more, ${counted(updates, 'table')}: not a schedule, not another job, not a person.`
              : 'Nothing runs it any more: not a schedule, not another job, not a person.'}
          </li>
          <li>
            {file
              ? 'The last file stays where it is.'
              : 'The data stays, and anyone can still read it.'}
          </li>
          {file ? null : (
            <li>What is built from it goes on with the last data.</li>
          )}
          <li>Nobody is told that it is late.</li>
        </ul>
      )}
      <p className="m-0 text-[12.5px] text-muted-foreground">
        phlo keeps it in the project’s files, in descriptions/.
      </p>
    </SayForm>
  )
}

/** Above a table that is off, with the way back. */
export function TurnedOffNotice({
  env,
  table,
  file,
}: {
  env: Env
  table: string
  file: boolean
}) {
  return (
    <Notice
      strip
      tone="quiet"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t-0"
    >
      <span>
        <b className="font-medium text-foreground">It’s turned off.</b> Nothing
        runs it, and {file ? 'the last file' : 'its data'} stays as it is.
      </span>
      <TurnOn
        env={env}
        what={{ asset_ids: [table] }}
        name={tableName(table)}
        file={file}
      />
    </Notice>
  )
}

/** The button that asks about it, for whoever may. */
export function TurnOn({
  label = 'Turn on',
  ...asked
}: Omit<Asked, 'off'> & { label?: string }) {
  const [open, setOpen] = React.useState(false)
  if (!useMayTurnOff()) return null
  return (
    <>
      <Button
        size="sm"
        variant="outline"
        aria-label={`${label}: ${asked.name}`}
        onClick={() => setOpen(true)}
      >
        <PowerIcon /> {label}
      </Button>
      <TurnOffDialog
        {...asked}
        off
        open={open}
        onClose={() => setOpen(false)}
      />
    </>
  )
}

/** Said of a table that is built from others which are off. */
export function OldInputs({ from }: { from: Array<MapTable> | undefined }) {
  const off = (from ?? []).filter(({ state }) => state === 'off')
  if (!off.length) return null
  const names = off.map(({ asset_id: id }) => tableName(id))
  return (
    <Said className="border-b border-line px-3 py-1.5">
      {off.length > 3 ? counted(off.length, 'table') : listed(names)}{' '}
      {are(off.length)} turned off, so this table goes on with{' '}
      {off.length === 1 ? 'its' : 'their'} last data.
    </Said>
  )
}
