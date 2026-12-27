/** One thing to choose in Settings: what it is, what it does, and the choice. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { CommandLine } from '@/components/activity/command-line'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import {
  isChosen,
  isOutOfReach,
  labelOf,
  same,
  valueOf,
  waitsFor,
} from '@/lib/settings-list'
import type { Draft, Row, Value } from '@/lib/settings-list'

export function SettingRow({
  rows,
  row,
  draft,
  suggestions,
  wrong,
  onChoose,
}: {
  rows: Array<Row>
  row: Row
  draft: Draft
  /** What it can be, for one that someone types. Other words work too. */
  suggestions?: Array<string>
  /** Why this could not be saved. */
  wrong?: string
  onChoose: (value: Value) => void
}) {
  const id = React.useId()
  const line = React.useRef<HTMLLIElement>(null)
  React.useEffect(() => {
    if (wrong) line.current?.scrollIntoView({ block: 'center' })
  }, [wrong])
  const value = valueOf(row, draft)
  const waits = waitsFor(rows, row, draft)
  return (
    <li
      ref={line}
      className="grid min-h-11 grid-cols-[minmax(0,1fr)] items-center gap-x-6 gap-y-1.5 border-b border-line-soft px-3 py-1.5 text-[13px] @min-[40rem]/page:grid-cols-[minmax(0,1fr)_240px]"
    >
      <div className="min-w-0">
        <span className="flex flex-wrap items-center gap-x-2">
          <span id={id} className="font-medium">
            {row.title}
          </span>
          {same(value, row.value) ? null : (
            <Badge variant="warn">Not saved</Badge>
          )}
        </span>
        <span className="block text-[12.5px] leading-snug text-muted-foreground">
          {waits ? <Waits id={waits.id} title={waits.title} /> : row.does}
          {isOutOfReach(row)
            ? ' Only the lakehouse’s own computer can turn this on:'
            : null}
        </span>
        {wrong ? (
          <Said as="span" tone="bad" className="block text-[12.5px]">
            {wrong}
          </Said>
        ) : null}
        {isOutOfReach(row) && row.command ? (
          <div className="my-1.5">
            <CommandLine command={row.command} />
          </div>
        ) : null}
      </div>
      <span className="flex min-w-0 items-center gap-3 @min-[40rem]/page:justify-end">
        {isChosen(row, draft) && !waits ? (
          <Button
            variant="link"
            className="order-last text-[12.5px] @min-[40rem]/page:order-none"
            title={`phlo starts with: ${labelOf(row, row.start)}`}
            aria-label={`Put ${row.title} back to ${labelOf(row, row.start)}`}
            onClick={() => onChoose(row.start)}
          >
            Reset
          </Button>
        ) : null}
        <Choice
          labelledBy={id}
          row={row}
          value={value}
          suggestions={suggestions}
          disabled={waits !== null || isOutOfReach(row)}
          onChoose={onChoose}
        />
      </span>
    </li>
  )
}

function Waits({ id, title }: { id: string; title: string | null }) {
  if (title) return <>First turn on “{title}”.</>
  return id === 'alerts' ? (
    <>
      First{' '}
      <Link
        to="/"
        search={(before) => ({ env: before.env, ask: 'alerts' })}
        className="text-link underline-offset-4 hover:underline"
      >
        say where alerts go
      </Link>
      .
    </>
  ) : (
    <>First turn on {id} in phlo.yaml.</>
  )
}

function Choice({
  labelledBy,
  row,
  value,
  suggestions = [],
  disabled,
  onChoose,
}: {
  labelledBy: string
  row: Row
  value: Value
  suggestions?: Array<string>
  disabled: boolean
  onChoose: (value: Value) => void
}) {
  const { choices, unit, placeholder } = row
  const list = React.useId()
  if (!choices)
    return (
      <span className="flex items-center gap-2">
        <Input
          aria-labelledby={labelledBy}
          value={String(value ?? '')}
          placeholder={placeholder}
          inputMode={unit ? 'numeric' : undefined}
          className={unit ? 'w-20 text-right' : 'w-44'}
          disabled={disabled}
          list={suggestions.length ? list : undefined}
          onChange={(event) => onChoose(event.target.value)}
        />
        {suggestions.length ? (
          <datalist id={list}>
            {suggestions.map((one) => (
              <option key={one} value={one} />
            ))}
          </datalist>
        ) : null}
        {unit ? (
          <span className="w-12 text-[12.5px] text-muted-foreground">
            {unit}
          </span>
        ) : null}
      </span>
    )
  if (
    choices.length === 2 &&
    choices.every((one) => typeof one.value === 'boolean')
  )
    return (
      <Switch
        aria-labelledby={labelledBy}
        checked={value === true}
        disabled={disabled}
        onCheckedChange={onChoose}
      />
    )
  return (
    <span className="w-44 shrink-0">
      <Select
        aria-label={row.title}
        value={JSON.stringify(value)}
        disabled={disabled}
        options={choices.map((one) => ({
          value: JSON.stringify(one.value),
          label: one.label,
        }))}
        onValueChange={(next) => onChoose(JSON.parse(next) as Value)}
      />
    </span>
  )
}
