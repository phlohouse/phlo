/** After how long without a load a table counts as late, and the way to set that where it shows. */
import * as React from 'react'
import { PencilIcon } from 'lucide-react'
import { saveDescriptions } from '@/lib/data/api/assistant'
import { counted, tableName } from '@/lib/words'
import { SayDialog, SayForm } from '@/components/assets/say-form'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import type { TableAbout } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

type Place = TableAbout['table']['late_after_from']
type LimitProps = {
  env: Env
  table: string
  seconds: number | null
  from: Place
}

/** From what a page knows about the table. */
export const LateAfterOf = ({
  env,
  about: { table, next_at: next },
}: {
  env: Env
  about: TableAbout
}) =>
  // Nobody waits for one that is off.
  table.state === 'off' ? null : (
    <LateAfter
      env={env}
      table={table.asset_id}
      seconds={table.late_after_seconds}
      from={table.late_after_from}
      // Without a schedule either, nothing says when it is late.
      missing={!table.late_after_seconds && !next}
    />
  )

/** The button for it. The page says beside it how the table is doing. */
export function LateAfter({
  missing,
  ...props
}: LimitProps & { missing: boolean }) {
  const [open, setOpen] = React.useState(false)
  if (!useActionPermission('v1_descriptions_save').allowed) return null
  const name = tableName(props.table)
  return (
    <>
      {missing ? (
        <Button
          variant="link"
          className="text-[length:inherit]"
          onClick={() => setOpen(true)}
        >
          Say when it’s late
        </Button>
      ) : (
        <Button
          size="icon-xs"
          variant="ghost"
          className="-my-1 align-middle"
          aria-label={`Change when ${name} is late`}
          onClick={() => setOpen(true)}
        >
          <PencilIcon />
        </Button>
      )}
      <SayDialog open={open} onClose={() => setOpen(false)}>
        <LimitForm {...props} onClose={() => setOpen(false)} />
      </SayDialog>
    </>
  )
}

/** What counts until someone sets it here. */
const elsewhere: Record<NonNullable<Place>, string> = {
  descriptions: '',
  incident_policy: 'as set for incidents',
  code: 'as its code says',
  settings: 'as the settings say for its layer',
}

const inDays = (hours: number) => hours >= 48 && hours % 24 === 0
const lasting = (hours: number) =>
  inDays(hours) ? counted(hours / 24, 'day') : counted(hours, 'hour')

function LimitForm({
  env,
  table,
  seconds,
  from,
  onClose,
}: LimitProps & { onClose: () => void }) {
  // One from the settings can be a part of an hour.
  const now = seconds === null ? null : seconds / 3600
  const [unit, setUnit] = React.useState<'hours' | 'days'>(
    now !== null && inDays(now) ? 'days' : 'hours',
  )
  const [count, setCount] = React.useState(
    now === null ? '' : String(Math.ceil(inDays(now) ? now / 24 : now)),
  )
  const hours = Number(count) * (unit === 'days' ? 24 : 1)
  const valid = /^\d+$/.test(count) && hours >= 1 && hours <= 87_600
  const save = (wanted: number) => () =>
    saveDescriptions({
      data: { env, asset_id: table, freshness_hours: wanted },
    })
  return (
    <SayForm
      title="When is this table late?"
      about={table}
      ready={valid && (from !== 'descriptions' || hours !== now)}
      save={save(hours)}
      off={
        from === 'descriptions'
          ? { label: 'Take the limit off', save: save(0) }
          : undefined
      }
      onClose={onClose}
    >
      <Field>
        <FieldLabel>Late when nothing has loaded it for</FieldLabel>
        <span className="flex gap-2">
          <Input
            type="number"
            min={1}
            step={1}
            value={count}
            className="w-24"
            onChange={(event) => setCount(event.target.value)}
          />
          <Select
            aria-label="Hours or days"
            className="w-28"
            value={unit}
            onValueChange={setUnit}
            options={[
              { value: 'hours', label: 'hours' },
              { value: 'days', label: 'days' },
            ]}
          />
        </span>
        <FieldDescription>
          Leave some room: loads that run once a day can be more than 24 hours
          apart, so 26 suits those. A late table shows as late here, and sends
          an alert if alerts are on.
        </FieldDescription>
      </Field>
      {now !== null && from && from !== 'descriptions' ? (
        <p className="m-0 text-[13px] text-text-2">
          It is late after {lasting(now)} now, {elsewhere[from]}. What you set
          here counts instead.
        </p>
      ) : null}
      <p className="m-0 text-[12.5px] text-muted-foreground">
        phlo keeps it in the project’s files, in descriptions/.
      </p>
    </SayForm>
  )
}
