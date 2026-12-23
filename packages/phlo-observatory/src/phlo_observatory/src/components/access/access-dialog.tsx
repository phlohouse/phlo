/** What an admin can do about who has access: each is signed, with a reason. */
import * as React from 'react'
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
  adminRoleSchema,
  changeMemberRoles,
  createInvitation,
  createServiceAccount,
  revokeServiceAccount,
} from '@/lib/data/api/admin'
import { errorWords } from '@/lib/words'
import type { Person } from '@/lib/access'
import type { AdminAccess, AdminRole } from '@/lib/data/api/admin'

export type AccessAsk =
  | { what: 'invite' }
  | { what: 'program' }
  | { what: 'roles'; person: Person }
  | { what: 'revoke'; person: Person }

type Catalog = AdminAccess['roleCatalog']
type Common = {
  catalog: Catalog
  onClose: () => void
  onDone: () => void
}
type Signed = { justification: string; confirmed: true; operationId: string }

export function AccessDialog({ ask, ...common }: Common & { ask: AccessAsk }) {
  switch (ask.what) {
    case 'invite':
      return <Invite {...common} />
    case 'program':
      return <NewProgram {...common} />
    case 'roles':
      return <ChangeRoles person={ask.person} {...common} />
    case 'revoke':
      return <Revoke person={ask.person} {...common} />
  }
}

function Invite({ catalog, ...common }: Common) {
  const [email, setEmail] = React.useState('')
  const [roles, setRoles] = React.useState<Array<AdminRole>>(['viewer'])
  return (
    <SignedDialog
      title="Invite someone"
      action="Invite them"
      doing="Inviting them"
      ready={/^\S+@\S+$/.test(email.trim()) && roles.length > 0}
      send={async (signed) =>
        (await createInvitation({ data: { email, roles, ...signed } })).token
      }
      after={(token) => (
        <>
          <p className="m-0">
            Send {email} this link. It works once, only for that email address,
            and you cannot see it again. phlo does not send it for you.
          </p>
          <CommandLine
            prompt=""
            what="the link"
            command={`${window.location.origin}/join?invitation=${token}`}
          />
        </>
      )}
      {...common}
    >
      <Field>
        <FieldLabel>Their email address</FieldLabel>
        <Input
          type="email"
          required
          autoComplete="off"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <FieldDescription>
          The one they sign in with. They still need an account with the sign-in
          service: an invitation only gives them a role here. If they were
          invited before, the older link stops working.
        </FieldDescription>
      </Field>
      <RoleChoice
        catalog={catalog}
        roles={roles}
        onChange={setRoles}
        without="service"
      />
    </SignedDialog>
  )
}

function NewProgram({ catalog, ...common }: Common) {
  const [name, setName] = React.useState('')
  const [roles, setRoles] = React.useState<Array<AdminRole>>(['service'])
  return (
    <SignedDialog
      title="Let a program in"
      action="Make its token"
      doing="Making its token"
      ready={name.trim().length > 0 && roles.length > 0}
      send={async (signed) =>
        (await createServiceAccount({ data: { name, roles, ...signed } })).token
      }
      after={(token) => (
        <>
          <p className="m-0">
            Give {name} this token. You cannot see it again. If it gets lost,
            make a new one and take this one back.
          </p>
          <CommandLine prompt="" what="the token" command={token} />
          <p className="m-0 text-text-2">
            It goes in the header of each request to the API: Authorization:
            Bearer, then the token.
          </p>
        </>
      )}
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
      <RoleChoice catalog={catalog} roles={roles} onChange={setRoles} />
    </SignedDialog>
  )
}

function ChangeRoles({
  person,
  catalog,
  ...common
}: Common & { person: Person }) {
  const [roles, setRoles] = React.useState<Array<AdminRole>>(() =>
    person.roles.flatMap((role) => adminRoleSchema.safeParse(role).data ?? []),
  )
  const same =
    roles.length === person.roles.length &&
    roles.every((role) => person.roles.includes(role))
  const lost = person.roles.filter((role) => !roles.some((one) => one === role))
  return (
    <SignedDialog
      title={`Change what ${person.name} can do`}
      action="Change it"
      doing="Changing it"
      ready={roles.length > 0 && !same}
      send={async (signed) => {
        await changeMemberRoles({
          data: {
            subject: person.subject,
            expectedVersion: person.version,
            roles,
            email: person.email,
            principalType: person.program ? 'service' : 'user',
            active: person.active,
            ...signed,
          },
        })
        return null
      }}
      {...common}
    >
      <RoleChoice catalog={catalog} roles={roles} onChange={setRoles} />
      {same ? null : (
        <p className="m-0">
          Now: {rolesInWords(person.roles)}
          <br />
          Then: {rolesInWords(roles)}
        </p>
      )}
      {person.from === 'file' ? (
        <Notice>
          Their role comes from .phlo/authorization/roles.yaml. What you choose
          here takes its place.
        </Notice>
      ) : null}
      {lost.includes('admin') ? (
        <Notice tone="warn">
          They stop being an admin right away. Make sure that someone else is
          one.
        </Notice>
      ) : null}
    </SignedDialog>
  )
}

function Revoke({
  person,
  catalog: _,
  ...common
}: Common & { person: Person }) {
  return (
    <SignedDialog
      title={`Take back the token of ${person.name}`}
      action="Take it back"
      doing="Taking it back"
      send={async (signed) => {
        await revokeServiceAccount({
          data: {
            subject: person.subject,
            expectedVersion: person.version,
            ...signed,
          },
        })
        return null
      }}
      {...common}
    >
      <p className="m-0">
        Its token stops working right away, and does not come back. What the
        program did before stays in the audit log.
      </p>
    </SignedDialog>
  )
}

/** Every role with what it comes down to, and more about each one that is chosen. */
function RoleChoice({
  catalog,
  roles,
  onChange,
  without,
}: {
  catalog: Catalog
  roles: Array<AdminRole>
  onChange: (roles: Array<AdminRole>) => void
  without?: AdminRole
}) {
  const known = catalog.policy_status === 'available'
  return (
    <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
      <legend className="p-0 pb-1.5 text-[13.5px] font-medium">
        What they can do
      </legend>
      {catalog.items.map((role) => {
        const name = adminRoleSchema.safeParse(role.name).data
        if (!name || !role.assignable || name === without) return null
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

/** Asks for the reason that goes with the signature, and sends it. */
function SignedDialog({
  title,
  action,
  doing,
  ready = true,
  send,
  after,
  onClose,
  onDone,
  children,
}: Omit<Common, 'catalog'> & {
  title: string
  action: string
  doing: string
  ready?: boolean
  /** Gives back what can be seen only once. */
  send: (signed: Signed) => Promise<string | null>
  after?: (secret: string) => React.ReactNode
  children: React.ReactNode
}) {
  const [justification, setJustification] = React.useState('')
  const [secret, setSecret] = React.useState<string | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  // The same for each try, so that a second one cannot do it twice.
  const operationId = React.useRef(crypto.randomUUID())
  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const found = await send({
        justification,
        confirmed: true,
        operationId: operationId.current,
      })
      onDone()
      if (found) setSecret(found)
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
        {secret && after ? (
          <>
            <DialogHeader>
              <DialogTitle>Copy this now</DialogTitle>
            </DialogHeader>
            <DialogBody className="flex flex-col gap-3">
              {after(secret)}
            </DialogBody>
            <DialogFooter>
              <Button onClick={onClose}>I have it</Button>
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
              <Field>
                <FieldLabel>Why</FieldLabel>
                <Textarea
                  required
                  maxLength={4000}
                  rows={2}
                  value={justification}
                  onChange={(event) => setJustification(event.target.value)}
                />
                <FieldDescription>
                  This is signed with your name, and kept in the audit log with
                  your reason.
                </FieldDescription>
              </Field>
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
                disabled={busy || !ready || !justification.trim()}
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
