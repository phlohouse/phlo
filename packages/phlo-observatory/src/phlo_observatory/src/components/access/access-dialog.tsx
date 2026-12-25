/** What an admin can do about who has access. Each is SQL, which they see before it runs. */
import * as React from 'react'
import { useSearch } from '@tanstack/react-router'
import { RoleAbilities } from '@/components/access/role-abilities'
import { CommandLine } from '@/components/activity/command-line'
import { Button } from '@/components/ui/button'
import { CheckLine } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input, Textarea } from '@/components/ui/input'
import { Notice, Said } from '@/components/ui/notice'
import { inShort, roleName, rolesInWords } from '@/lib/access'
import {
  dropRoleSql,
  newRoleSql,
  readTables,
  removeSql,
  rolesSql,
  strangers,
  tablesInWords,
  tablesOf,
  tablesSql,
  unreadable,
} from '@/lib/access-sql'
import {
  changeAccess,
  createServiceAccount,
  revokeServiceAccount,
} from '@/lib/data/api/admin'
import { getReadable } from '@/lib/data/api/catalog'
import { useRead } from '@/lib/use-read'
import { counted, errorWords } from '@/lib/words'
import type { Person } from '@/lib/access'
import type { AdminAccess, AdminRoleView } from '@/lib/data/api/admin'

export type AccessAsk =
  | { what: 'add' }
  | { what: 'program' }
  | { what: 'roles'; person: Person }
  | { what: 'remove'; person: Person }
  | { what: 'new-role' }
  | { what: 'tables'; role: AdminRoleView }
  | { what: 'drop-role'; role: AdminRoleView }

type Catalog = AdminAccess['roleCatalog']
export type Common = {
  catalog: Catalog
  onClose: () => void
  onDone: () => void
}

export function AccessDialog({ ask, ...common }: Common & { ask: AccessAsk }) {
  switch (ask.what) {
    case 'add':
      return <Add {...common} />
    case 'program':
      return <NewProgram {...common} />
    case 'roles':
      return <ChangeRoles person={ask.person} {...common} />
    case 'remove':
      return ask.person.token === null ? (
        <Remove person={ask.person} {...common} />
      ) : (
        <Revoke person={ask.person} token={ask.person.token} {...common} />
      )
    case 'new-role':
      return <NewRole {...common} />
    case 'tables':
      return <ChooseTables role={ask.role} {...common} />
    case 'drop-role':
      return <DropRole role={ask.role} {...common} />
  }
}

const as = ({ program, subject }: Person) =>
  ({ kind: program ? 'service' : 'user', subject }) as const

function Add(common: Common) {
  const { catalog } = common
  const [subject, setSubject] = React.useState('')
  const [roles, setRoles] = React.useState<Array<string>>(['viewer'])
  const name = subject.trim()
  const has = catalog.subjects.find(
    (one) => one.kind === 'user' && one.subject === name,
  )
  return (
    <SqlDialog
      title="Add someone"
      action="Add them"
      doing="Adding them"
      sql={
        name && roles.length
          ? rolesSql({ kind: 'user', subject: name }, has?.roles ?? [], roles)
          : ''
      }
      {...common}
    >
      <Field>
        <FieldLabel>Their email address or user name</FieldLabel>
        <Input
          required
          autoComplete="off"
          value={subject}
          onChange={(event) => setSubject(event.target.value)}
        />
        <FieldDescription>
          The one they sign in with. They need an account with your sign-in
          service. This gives it a role here.
        </FieldDescription>
      </Field>
      {has ? (
        <Notice>They are here already, as {rolesInWords(has.roles)}.</Notice>
      ) : null}
      <RoleChoice catalog={catalog} roles={roles} onChange={setRoles} />
    </SqlDialog>
  )
}

function NewProgram(common: Common) {
  const [name, setName] = React.useState('')
  const [roles, setRoles] = React.useState<Array<string>>(['service'])
  // The same for each try, so that a second one cannot make a second token.
  const operationId = React.useRef(crypto.randomUUID())
  return (
    <ReasonDialog
      title="Let a program in"
      action="Make its token"
      doing="Making its token"
      ready={name.trim().length > 0 && roles.length > 0}
      send={async (reason) => {
        const { token } = await createServiceAccount({
          data: { name, roles, reason, operationId: operationId.current },
        })
        return {
          title: 'Copy this now',
          close: 'I have it',
          said: (
            <>
              <p className="m-0">
                Give {name} this token. You cannot see it again. If it gets
                lost, make a new one and take this one back.
              </p>
              <CommandLine prompt="" what="the token" command={token} />
              <p className="m-0 text-text-2">
                It goes in the header of each request to the API: Authorization:
                Bearer, then the token.
              </p>
            </>
          ),
        }
      }}
      {...common}
    >
      <Field>
        <FieldLabel>What to call it</FieldLabel>
        <Input
          required
          maxLength={120}
          autoComplete="off"
          placeholder="monthly-report"
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
      </Field>
      <RoleChoice catalog={common.catalog} roles={roles} onChange={setRoles} />
    </ReasonDialog>
  )
}

function ChangeRoles({ person, ...common }: Common & { person: Person }) {
  const [roles, setRoles] = React.useState(person.roles)
  const sql = rolesSql(as(person), person.roles, roles)
  const loses = person.roles.includes('admin') && !roles.includes('admin')
  return (
    <SqlDialog
      title={`Change what ${person.name} can do`}
      action="Change it"
      doing="Changing it"
      sql={sql}
      {...common}
    >
      <RoleChoice catalog={common.catalog} roles={roles} onChange={setRoles} />
      {sql ? (
        <p className="m-0">
          Now: {rolesInWords(person.roles)}
          <br />
          Then: {rolesInWords(roles)}
        </p>
      ) : null}
      {roles.length ? null : (
        <Notice tone="warn">
          Without a role they cannot see anything here, whatever groups they are
          in.
        </Notice>
      )}
      {loses ? (
        <Notice tone="warn">They stop being an admin right away.</Notice>
      ) : null}
    </SqlDialog>
  )
}

function Remove({ person, ...common }: Common & { person: Person }) {
  return (
    <SqlDialog
      title={`Remove ${person.name}`}
      action="Remove"
      doing="Removing"
      sql={removeSql(as(person))}
      {...common}
    >
      <p className="m-0">
        {person.program
          ? 'It loses its roles here right away.'
          : 'They lose their roles here right away. Someone in a group of your sign-in service that has a role gets that one again. To keep them out, take their account away there.'}
      </p>
    </SqlDialog>
  )
}

function Revoke({
  person,
  token,
  ...common
}: Common & { person: Person; token: number }) {
  return (
    <ReasonDialog
      title={`Take back the token of ${person.name}`}
      action="Take it back"
      doing="Taking it back"
      send={async (reason) => {
        await revokeServiceAccount({
          data: { subject: person.subject, expectedVersion: token, reason },
        })
        return null
      }}
      {...common}
    >
      <p className="m-0">
        Its token stops working right away, and does not come back.
      </p>
    </ReasonDialog>
  )
}

/** Which tables a role may read and change, one field for each. */
function TableFields({
  read,
  write,
  onRead,
  onWrite,
}: {
  read: string
  write: string
  onRead: (words: string) => void
  onWrite: (words: string) => void
}) {
  const { env } = useSearch({ from: '/_app' })
  const { value: there } = useRead(['readable', env], () =>
    getReadable({ data: { env, role: null } }),
  )
  const asked = [...readTables(read), ...readTables(write)]
  const wrong = unreadable(asked)
  // A list that was cut short cannot say what is missing.
  const unknown =
    there && !there.truncated && !wrong ? strangers(asked, there.schemas) : []
  return (
    <>
      <Field>
        <FieldLabel>Tables it may read</FieldLabel>
        <Input
          autoComplete="off"
          placeholder="gold, silver.orders"
          value={read}
          onChange={(event) => onRead(event.target.value)}
        />
        <FieldDescription>
          A schema such as gold, one table such as silver.orders, or * for every
          table. Put commas between them.
        </FieldDescription>
      </Field>
      <Field>
        <FieldLabel>Tables it may change with SQL</FieldLabel>
        <Input
          autoComplete="off"
          value={write}
          onChange={(event) => onWrite(event.target.value)}
        />
      </Field>
      {wrong ? (
        <Said tone="bad">
          {wrong} is not a schema or a table. Write gold or gold.orders.
        </Said>
      ) : null}
      {unknown.length ? (
        <Said tone="warn">
          There is no {tablesInWords(unknown)} now. The rule counts once there
          is one, so check how you wrote it.
        </Said>
      ) : null}
    </>
  )
}

function useTables(before: { read: string; write: string }) {
  const [read, onRead] = React.useState(before.read)
  const [write, onWrite] = React.useState(before.write)
  const tables = { read: readTables(read), write: readTables(write) }
  return {
    fields: { read, write, onRead, onWrite },
    tables: unreadable([...tables.read, ...tables.write]) ? null : tables,
  }
}

function NewRole(common: Common) {
  const [name, setName] = React.useState('')
  const [about, setAbout] = React.useState('')
  const { fields, tables } = useTables({ read: '', write: '' })
  const known = name.trim().toLowerCase()
  const taken = common.catalog.items.some((role) => role.name === known)
  return (
    <SqlDialog
      title="Make a role"
      action="Make it"
      doing="Making it"
      sql={known && !taken && tables ? newRoleSql(known, about, tables) : ''}
      {...common}
    >
      <Field>
        <FieldLabel>What to call it</FieldLabel>
        <Input
          required
          maxLength={64}
          autoComplete="off"
          placeholder="finance"
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        {taken ? (
          <Said tone="bad">There is a role {known} already.</Said>
        ) : null}
      </Field>
      <Field>
        <FieldLabel>What it is for</FieldLabel>
        <Input
          maxLength={200}
          autoComplete="off"
          value={about}
          onChange={(event) => setAbout(event.target.value)}
        />
      </Field>
      <TableFields {...fields} />
    </SqlDialog>
  )
}

function ChooseTables({ role, ...common }: Common & { role: AdminRoleView }) {
  const before = tablesOf(role)
  const { fields, tables } = useTables({
    read: tablesInWords(before.read),
    write: tablesInWords(before.write),
  })
  return (
    <SqlDialog
      title={`Choose the tables of ${roleName(role.name)}`}
      action="Save"
      doing="Saving"
      sql={tables ? tablesSql(role.name, before, tables) : ''}
      {...common}
    >
      <TableFields {...fields} />
      {role.built_in ? (
        <p className="m-0 text-text-2">
          This comes on top of what the other rules of the role allow.
        </p>
      ) : null}
    </SqlDialog>
  )
}

function DropRole({ role, ...common }: Common & { role: AdminRoleView }) {
  const having = common.catalog.subjects.filter(({ roles }) =>
    roles.includes(role.name),
  )
  return (
    <SqlDialog
      title={`Drop the role ${roleName(role.name)}`}
      action="Drop it"
      doing="Dropping it"
      sql={dropRoleSql(role.name)}
      {...common}
    >
      <p className="m-0">
        Its rules go with it.{' '}
        {having.length
          ? `${counted(having.length, 'person or program has', 'people or programs have')} it, and lose it right away: ${having.map(({ subject }) => subject).join(', ')}.`
          : 'Nobody has it by name.'}
      </p>
    </SqlDialog>
  )
}

/** Every role with what it comes down to, and more about each one that is chosen. */
function RoleChoice({
  catalog,
  roles,
  onChange,
}: {
  catalog: Catalog
  roles: Array<string>
  onChange: (roles: Array<string>) => void
}) {
  const known = catalog.policy_status === 'available'
  return (
    <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
      <legend className="p-0 pb-1.5 text-[13.5px] font-medium">
        What they can do
      </legend>
      {catalog.items.map((role) => {
        const { name } = role
        const chosen = roles.includes(name)
        return (
          <div key={name} className="flex flex-col gap-1.5">
            <CheckLine
              checked={chosen}
              onCheckedChange={(checked) =>
                onChange(
                  checked === true
                    ? [...roles, name]
                    : roles.filter((one) => one !== name),
                )
              }
            >
              <span className="font-medium">{roleName(name)}</span>
              <span className="text-text-3"> {inShort(role, known)}</span>
            </CheckLine>
            {chosen && known && role.policies.length ? (
              <div className="pl-6">
                <RoleAbilities roles={[role]} only />
              </div>
            ) : null}
          </div>
        )
      })}
    </fieldset>
  )
}

/** Shows the SQL that does it, runs it, and says what someone may not expect of it. */
export function SqlDialog({
  sql,
  children,
  ...dialog
}: Common & {
  title: string
  action: string
  doing: string
  /** Empty while there is nothing to do yet. */
  sql: string
  children: React.ReactNode
}) {
  return (
    <ReasonDialog
      ready={sql !== ''}
      send={async (reason) => {
        const { did, notes } = await changeAccess({ data: { sql, reason } })
        return notes.length
          ? {
              title: 'It is done',
              close: 'Close',
              said: (
                <>
                  <p className="m-0">{did.join(' ')}</p>
                  {notes.map((note) => (
                    <Notice key={note}>{note}</Notice>
                  ))}
                </>
              ),
            }
          : null
      }}
      {...dialog}
    >
      {children}
      {sql ? (
        <div className="flex flex-col gap-1.5">
          <span className="text-[13px] text-text-2">
            The same in SQL, for the Query page or a notebook
          </span>
          <CommandLine prompt="" what="the SQL" command={sql} />
        </div>
      ) : null}
    </ReasonDialog>
  )
}

type After = { title: string; close: string; said: React.ReactNode }

/** Asks for a reason where one has to be kept, does it, and shows what is left to say. */
function ReasonDialog({
  catalog,
  title,
  action,
  doing,
  ready = true,
  send,
  onClose,
  onDone,
  children,
}: Common & {
  title: string
  action: string
  doing: string
  ready?: boolean
  send: (reason: string) => Promise<After | null>
  children: React.ReactNode
}) {
  const [reason, setReason] = React.useState('')
  const [after, setAfter] = React.useState<After | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  const needed = catalog.needs_reason
  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const left = await send(reason)
      onDone()
      if (left) setAfter(left)
      else onClose()
    } catch (cause) {
      setError(errorWords(cause))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog
      open
      onOpenChange={(open) => (open || busy ? undefined : onClose())}
    >
      <DialogContent>
        {after ? (
          <>
            <DialogHeader>
              <DialogTitle>{after.title}</DialogTitle>
            </DialogHeader>
            <DialogBody className="flex flex-col gap-3">
              {after.said}
            </DialogBody>
            <DialogFooter>
              <Button onClick={onClose}>{after.close}</Button>
            </DialogFooter>
          </>
        ) : (
          <form
            className="flex min-h-0 flex-col"
            onSubmit={(event) => void submit(event)}
          >
            <DialogHeader>
              <DialogTitle>{title}</DialogTitle>
            </DialogHeader>
            <DialogBody className="flex flex-col gap-4">
              {children}
              {needed ? (
                <Field>
                  <FieldLabel>Why</FieldLabel>
                  <Textarea
                    required
                    maxLength={4000}
                    rows={2}
                    value={reason}
                    onChange={(event) => setReason(event.target.value)}
                  />
                  <FieldDescription>
                    This is signed with your name, and kept in the audit log
                    with your reason.
                  </FieldDescription>
                </Field>
              ) : null}
              {error ? <Said tone="bad">{error}</Said> : null}
            </DialogBody>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={busy}
                onClick={onClose}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={busy || !ready || (needed && !reason.trim())}
              >
                {busy ? doing : action}
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}
