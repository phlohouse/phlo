/** Shows the tables that somebody dropped, and brings one back with its rows. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import {
  getDroppedTables,
  restoreDroppedTable,
} from '@/lib/data/api/dropped-tables'
import { moment, useTimeZone } from '@/lib/time'
import { counted, errorWords } from '@/lib/words'
import { EmptyState } from '@/components/phlo/states'
import { Mono } from '@/components/phlo/status'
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
import { Input } from '@/components/ui/input'
import { Notice, Said } from '@/components/ui/notice'
import type { DroppedTable, DroppedTables } from '@/lib/data/api/dropped-tables'
import type { Env } from '@/lib/data/types'

const LATELY = 30
const LONG_AGO = 3650

function Line({ env, table: dropped }: { env: Env; table: DroppedTable }) {
  const { table, drop_id, name_taken: taken } = dropped
  const router = useRouter()
  const zone = useTimeZone()
  const [name, setName] = React.useState(`${table}_before`)
  const [back, setBack] = React.useState<string>()
  const [trouble, setTrouble] = React.useState<string>()
  const [busy, startWork] = React.useTransition()
  const now = new Date().toISOString()
  const bringBack = () =>
    startWork(async () => {
      try {
        const done = await restoreDroppedTable({
          data: { env, table, drop_id, as_name: taken ? name : undefined },
        })
        setTrouble(undefined)
        setBack(done.table)
        void router.invalidate()
      } catch (error) {
        setTrouble(errorWords(error))
      }
    })
  return (
    <li className="flex flex-col gap-1.5 border-b border-line-soft py-2.5 last:border-0">
      <form
        className="flex flex-wrap items-center gap-x-3 gap-y-1.5"
        onSubmit={(event) => {
          event.preventDefault()
          bringBack()
        }}
      >
        <div className="min-w-40 flex-1">
          <Mono className="[overflow-wrap:anywhere]">{table}</Mono>
          <p className="m-0 text-[12.5px] text-muted-foreground">
            Dropped {moment(dropped.dropped_at, zone, now)}
            {dropped.dropped_by ? ` by ${dropped.dropped_by}` : ''}
            {dropped.kept_until
              ? `, kept until ${moment(dropped.kept_until, zone, now)}`
              : ''}
          </p>
        </div>
        {back || !dropped.may_restore ? null : (
          <Button type="submit" variant="outline" disabled={busy}>
            {busy ? 'Bringing it back…' : 'Bring it back'}
          </Button>
        )}
        {taken && !back && dropped.may_restore ? (
          <label className="flex w-full flex-wrap items-center gap-x-2 gap-y-1 text-[12.5px] text-muted-foreground">
            There is a table of that name again. Call this one
            <Input
              className="min-w-40 flex-1"
              value={name}
              disabled={busy}
              required
              onChange={(event) => setName(event.target.value)}
            />
          </label>
        ) : null}
      </form>
      {back ? <Said tone="info">{back} is back, with its rows.</Said> : null}
      {trouble ? <Said tone="bad">{trouble}</Said> : null}
    </li>
  )
}

/** Instead of a table that somebody dropped: that it is gone, and the way back. */
export function DroppedHere({
  env,
  dropped,
}: {
  env: Env
  dropped: DroppedTable
}) {
  return (
    <section
      aria-label="This table was dropped"
      className="flex flex-col gap-2 px-3 py-3 @two/page:p-4"
    >
      <Notice tone="warn">
        This table was dropped, so it has no rows now. What is built from it
        keeps the rows of its last load.
      </Notice>
      <ul className="m-0 list-none p-0">
        <Line env={env} table={dropped} />
      </ul>
      <Said>
        It comes back with the rows that it had. Loading it instead makes a new
        table, with only what the load brings.
      </Said>
    </section>
  )
}

function Found({ env, found }: { env: Env; found: DroppedTables }) {
  if (found.unavailable)
    return (
      <EmptyState title="Dropped tables are gone here">
        {found.unavailable}
      </EmptyState>
    )
  if (!found.items.length)
    return (
      <EmptyState title="No dropped tables">
        {found.days < LONG_AGO
          ? `No table that you may see was dropped in the last ${counted(found.days, 'day')}.`
          : 'There is none that can still be brought back.'}
      </EmptyState>
    )
  return (
    <ul aria-label="Dropped tables" className="m-0 list-none p-0">
      {found.items.map((table) => (
        <Line key={table.drop_id} env={env} table={table} />
      ))}
    </ul>
  )
}

export function DroppedTables({
  env,
  onClose,
}: {
  env: Env
  onClose: () => void
}) {
  const [days, setDays] = React.useState(LATELY)
  const [found, setFound] = React.useState<DroppedTables>()
  const [trouble, setTrouble] = React.useState<string>()
  React.useEffect(() => {
    let active = true
    getDroppedTables({ data: { env, days } })
      .then((answer) => active && setFound(answer))
      .catch((error) => active && setTrouble(errorWords(error)))
    return () => {
      active = false
    }
  }, [env, days])
  const looking = !trouble && found?.days !== days
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Dropped tables</DialogTitle>
          <DialogDescription>
            A table comes back with the rows that it had when it was dropped.
          </DialogDescription>
        </DialogHeader>
        <DialogBody>
          {found && !trouble ? <Found env={env} found={found} /> : null}
          {looking ? <Said tone="info">Looking for them…</Said> : null}
          {trouble ? <Said tone="bad">{trouble}</Said> : null}
        </DialogBody>
        <DialogFooter>
          {found && !found.unavailable && days < LONG_AGO ? (
            <Button variant="outline" onClick={() => setDays(LONG_AGO)}>
              Look further back
            </Button>
          ) : null}
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
