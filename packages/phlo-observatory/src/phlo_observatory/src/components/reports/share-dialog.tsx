/** Who may open a report, who may change it, when it is built and where it goes. */
import * as React from 'react'
import { XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { CheckLine } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Heading } from '@/components/ui/heading'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { getReportChoices } from '@/lib/data/api/reports'
import { CRON_PRESETS, describeCron } from '@/lib/notebook'
import { useTimeZone } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { listed } from '@/lib/words'
import type {
  Report,
  ReportChoices,
  ReportPeople,
  ReportSettings,
} from '@/lib/data/api/reports'
import type { Env } from '@/lib/data/types'

const none: ReportChoices = { users: [], roles: [], destinations: [] }

type Right = 'open' | 'change'
type Shared = { kind: 'users' | 'roles'; name: string; right: Right }

/** Everyone with a right of their own, once each. Whoever may change it may open it too. */
export function sharedWith({
  readers,
  editors,
}: Pick<ReportSettings, 'readers' | 'editors'>): Array<Shared> {
  return (['users', 'roles'] as const).flatMap((kind) => [
    ...editors[kind].map((name): Shared => ({ kind, name, right: 'change' })),
    ...readers[kind]
      .filter((name) => !editors[kind].includes(name))
      .map((name): Shared => ({ kind, name, right: 'open' })),
  ])
}

/** The two lists that the report keeps, from the one that people see. */
export function asLists(shared: Array<Shared>, everyone: boolean) {
  const people = (right: Right): ReportPeople => {
    const names = (kind: Shared['kind']) =>
      shared
        .filter((one) => one.kind === kind && one.right === right)
        .map(({ name }) => name)
    return {
      users: names('users'),
      roles: names('roles'),
      everyone: right === 'open' && everyone,
    }
  }
  return { readers: people('open'), editors: people('change') }
}

function Part({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <section className="flex flex-col gap-2">
      <Heading level={3} size="small">
        {title}
      </Heading>
      {children}
    </section>
  )
}

type Typed = Pick<Shared, 'kind' | 'name'>

function AddSomeone({
  choices,
  shared,
  typed,
  onType,
  onAdd,
}: {
  choices: ReportChoices
  shared: Array<Shared>
  typed: Typed
  onType: (typed: Typed) => void
  onAdd: (one: Shared) => void
}) {
  const { kind, name } = typed
  const list = React.useId()
  const wanted = name.trim()
  const there = shared.some((one) => one.kind === kind && one.name === wanted)
  const add = () => {
    if (!wanted || there) return
    onAdd({ kind, name: wanted, right: 'open' })
    onType({ kind, name: '' })
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Select
        aria-label="A person or a role"
        className="w-28"
        value={kind}
        onValueChange={(next) => onType({ kind: next, name })}
        options={[
          { value: 'users', label: 'A person' },
          { value: 'roles', label: 'A role' },
        ]}
      />
      <Input
        aria-label={kind === 'users' ? 'Name or email address' : 'Role'}
        placeholder={kind === 'users' ? 'Name or email address' : 'Role'}
        list={list}
        value={name}
        className="min-w-0 flex-1 basis-40"
        onChange={(event) => onType({ kind, name: event.target.value })}
        onKeyDown={(event) => {
          if (event.key !== 'Enter') return
          event.preventDefault()
          add()
        }}
      />
      <datalist id={list}>
        {choices[kind].map((one) => (
          <option key={one} value={one} />
        ))}
      </datalist>
      <Button variant="outline" disabled={!wanted || there} onClick={add}>
        Add
      </Button>
    </div>
  )
}

function SharedList({
  shared,
  onChange,
}: {
  shared: Array<Shared>
  onChange: (shared: Array<Shared>) => void
}) {
  if (!shared.length) return null
  return (
    <ul
      aria-label="People and roles"
      className="m-0 list-none rounded-lg border border-line p-0"
    >
      {shared.map((one) => (
        <li
          key={`${one.kind}:${one.name}`}
          className="flex items-center gap-2 border-b border-line-soft px-2.5 py-1 text-[13px] last:border-b-0"
        >
          <span className="min-w-0 flex-1 truncate" title={one.name}>
            {one.name}
            {one.kind === 'roles' ? (
              <span className="text-muted-foreground"> (role)</span>
            ) : null}
          </span>
          <Select
            size="sm"
            className="w-36"
            aria-label={`What ${one.name} may do`}
            value={one.right}
            onValueChange={(right) =>
              onChange(
                shared.map((other) =>
                  other === one ? { ...one, right } : other,
                ),
              )
            }
            options={[
              { value: 'open', label: 'Can open it' },
              { value: 'change', label: 'Can change it' },
            ]}
          />
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label={`Remove ${one.name}`}
            onClick={() => onChange(shared.filter((other) => other !== one))}
          >
            <XIcon />
          </Button>
        </li>
      ))}
    </ul>
  )
}

const afterLoads = ''

/** After its tables load, or at a time of its own. */
function When({
  cron,
  onChange,
}: {
  cron: string | null
  onChange: (cron: string | null) => void
}) {
  const zone = useTimeZone()
  const preset = CRON_PRESETS.some((one) => one.cron === cron)
  const [own, setOwn] = React.useState(cron !== null && !preset)
  return (
    <>
      <Select
        aria-label="When it is updated"
        value={own ? 'own' : (cron ?? afterLoads)}
        onValueChange={(next) => {
          setOwn(next === 'own')
          if (next === 'own') onChange(cron ?? CRON_PRESETS[1].cron)
          else onChange(next || null)
        }}
        options={[
          { value: afterLoads, label: 'Each time its tables load' },
          ...CRON_PRESETS.map((one) => ({ value: one.cron, label: one.label })),
          { value: 'own', label: 'Another time' },
        ]}
      />
      {own ? (
        <label className="flex flex-col gap-1.5 text-[12.5px] text-muted-foreground">
          <Input
            aria-label="Cron expression"
            value={cron ?? ''}
            onChange={(event) => onChange(event.target.value)}
            className="font-mono text-[12.5px]"
          />
          <span>
            {describeCron(cron ?? '')}, in {zone} time. Minute, hour, day of
            month, month, day of week.
          </span>
        </label>
      ) : null}
    </>
  )
}

function Places({
  chosen,
  known,
  onChange,
}: {
  chosen: Array<string>
  known: Array<string>
  onChange: (places: Array<string>) => void
}) {
  const places = [...new Set([...known, ...chosen])]
  if (!places.length)
    return (
      <Said>
        To send it to a bucket or an SFTP server, add that place to phlo.yaml
        under exports.destinations.
      </Said>
    )
  return (
    <div className="flex flex-col gap-1.5">
      {places.map((place) => (
        <CheckLine
          key={place}
          className="text-[13px]"
          checked={chosen.includes(place)}
          onCheckedChange={(on) =>
            onChange(
              on ? [...chosen, place] : chosen.filter((one) => one !== place),
            )
          }
        >
          Send each build to {place}
        </CheckLine>
      ))}
    </div>
  )
}

/** The tables stay as they are: someone who opens a report sees what its author could. */
function whatTheySee(tables: Array<string>) {
  const from = tables.length ? ` from ${listed(tables)}` : ''
  return `People see what the report shows${from}, even if they may not open its tables themselves.`
}

export function ShareDialog({
  env,
  report,
  settings,
  onSave,
  onClose,
}: {
  env: Env
  report: Report
  settings: ReportSettings
  /** Resolves to what is wrong, or null once it is saved. */
  onSave: (settings: ReportSettings) => Promise<string | null>
  onClose: () => void
}) {
  const { summary } = report
  const [shared, setShared] = React.useState(() => sharedWith(settings))
  const [typed, setTyped] = React.useState<Typed>({ kind: 'users', name: '' })
  const [everyone, setEveryone] = React.useState(settings.readers.everyone)
  const [cron, setCron] = React.useState(settings.cron)
  const [places, setPlaces] = React.useState(settings.deliver_to)
  const [pdf, setPdf] = React.useState(settings.pdf)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const choices = useRead(['report-choices', env], () =>
    getReportChoices({ data: { env } }),
  )
  const known = choices.value ?? none
  const save = async () => {
    setBusy(true)
    setError(null)
    // A name that someone typed and did not add is meant too.
    const name = typed.name.trim()
    const all =
      !name ||
      shared.some((one) => one.kind === typed.kind && one.name === name)
        ? shared
        : [...shared, { ...typed, name, right: 'open' as const }]
    const failure = await onSave({
      ...asLists(all, everyone),
      cron: cron?.trim() || null,
      deliver_to: places,
      pdf,
    })
    setBusy(false)
    if (failure) setError(failure)
    else onClose()
  }
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-[560px]">
        <DialogHeader>
          <DialogTitle>Share “{summary.title}”</DialogTitle>
          <DialogDescription>{whatTheySee(summary.tables)}</DialogDescription>
        </DialogHeader>
        <DialogBody className="flex flex-col gap-5">
          <Part title="Who it is for">
            <SharedList shared={shared} onChange={setShared} />
            <AddSomeone
              choices={known}
              shared={shared}
              typed={typed}
              onType={setTyped}
              onAdd={(one) => setShared([...shared, one])}
            />
            <CheckLine
              className="text-[13px]"
              checked={everyone}
              onCheckedChange={(on) => setEveryone(on)}
            >
              Everyone who can sign in here can open it
            </CheckLine>
          </Part>
          <Part title="When it is updated">
            <When cron={cron} onChange={setCron} />
          </Part>
          <Part title="Where it goes">
            <Places
              chosen={places}
              known={known.destinations}
              onChange={setPlaces}
            />
            <CheckLine
              className="text-[13px]"
              checked={pdf}
              onCheckedChange={(on) => setPdf(on)}
            >
              Make a PDF of each build too
            </CheckLine>
          </Part>
          <Said tone="bad">{error ?? choices.error}</Said>
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={busy} onClick={() => void save()}>
            {busy ? 'Saving…' : 'Save'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
