/** Defines membership, invitation, and service-account administration. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { PlusIcon } from 'lucide-react'
import {
  changeMemberRoles,
  checkMyPermission,
  createInvitation,
  createServiceAccount,
  getAdminIdentity,
  revokeServiceAccount,
} from '@/lib/data/api/admin'
import { Eyebrow, PageHeader } from '@/components/phlo/page'
import { SettingsFrame } from '@/components/settings/frame'
import { Avatar } from '@/components/ui/avatar'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { CheckLine } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Field, FieldLabel } from '@/components/ui/field'
import { Input, Textarea } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/menu'
import { Select } from '@/components/ui/select'
import { cn } from '@/lib/utils'
import { DataTable } from '@/components/ui/table'
import type {
  AdminMember,
  AdminRole,
  AdminRoleCatalog,
  AdminServiceAccount,
} from '@/lib/data/api/admin'

export const Route = createFileRoute('/_app/settings/members')({
  loader: () => getAdminIdentity(),
  head: () => ({ meta: [{ title: 'Members and access · phlo' }] }),
  component: MembersPage,
})

const RoleCatalogContext = React.createContext<AdminRoleCatalog>({
  assignment_scope: 'installation',
  policy_status: 'unavailable',
  items: [],
})
function useRoleOptions() {
  return React.useContext(RoleCatalogContext).items.map(({ name }) => ({
    value: name,
    label: name[0].toUpperCase() + name.slice(1),
  }))
}

function MembersPage() {
  const data = Route.useLoaderData()
  const router = useRouter()
  const refresh = () => router.invalidate()
  React.useEffect(() => {
    if (window.location.hash === '#service-accounts')
      document.getElementById('service-accounts')?.scrollIntoView()
  }, [])

  return (
    <RoleCatalogContext.Provider value={data.roleCatalog}>
      <SettingsFrame
        header={
          <PageHeader
            crumbs={[{ label: 'Lakehouse', to: '/services' }]}
            title="People and access"
            actions={<InviteButton onDone={refresh} />}
          />
        }
      >
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto xl:flex-row xl:overflow-hidden">
          <section className="flex min-w-0 flex-1 flex-col gap-[26px] p-4 xl:overflow-y-auto lg:px-6 lg:py-5">
            <div className="flex flex-col">
              <div className="flex items-baseline gap-2.5 pb-2">
                <h2 className="m-0 text-[15px] font-medium">People</h2>
                <span className="text-[13px] text-muted-foreground">
                  {data.members.filter((member) => member.active).length} active
                  ·{' '}
                  {
                    data.invitations.filter(
                      (invite) => invite.status === 'pending',
                    ).length
                  }{' '}
                  pending
                </span>
              </div>
              <PeopleTable
                members={data.members}
                invitations={data.invitations.filter(
                  (invite) => invite.status === 'pending',
                )}
                onDone={refresh}
              />
            </div>

            <div id="service-accounts" className="flex scroll-mt-4 flex-col">
              <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-2 pb-2">
                <h2 className="m-0 text-[15px] font-medium">
                  Service accounts
                </h2>
                <span className="text-[13px] text-muted-foreground">
                  Machines that access Phlo
                </span>
                <ServiceAccountButton onDone={refresh} />
              </div>
              <DataTable
                label="Service accounts"
                stacks
                rows={data.serviceAccounts}
                rowKey={(account) => account.subject}
                empty="No service accounts."
                columns={[
                  {
                    key: 'account',
                    head: 'Account',
                    kind: 'code',
                    title: (account) => account.subject,
                    className: 'max-lg:flex-1',
                    cell: (account) => account.name,
                  },
                  {
                    key: 'roles',
                    head: 'Roles',
                    wrap: true,
                    cell: (account) => account.roles.join(', '),
                  },
                  {
                    key: 'status',
                    head: 'Status',
                    width: '110px',
                    cell: (account) => (
                      <Badge variant={account.active ? 'ok' : 'neutral'}>
                        {account.active ? 'Active' : 'Revoked'}
                      </Badge>
                    ),
                  },
                  {
                    key: 'actions',
                    head: 'Actions',
                    width: '110px',
                    cell: (account) =>
                      account.active ? (
                        <RevokeServiceAccount
                          account={account}
                          onDone={refresh}
                        />
                      ) : null,
                  },
                ]}
              />
            </div>
          </section>
          <aside
            aria-label="Roles"
            className="flex shrink-0 flex-col border-t border-line bg-raised px-4 py-5 xl:w-[300px] xl:overflow-y-auto xl:border-t-0 xl:border-l xl:px-[22px]"
          >
            <Eyebrow className="pb-1">Access model</Eyebrow>
            <p className="text-xs text-muted-foreground">
              Supported assignment roles below show candidate policy rules, not
              guaranteed access. Resource and attribute conditions must match;
              denies take precedence. Unmatched actions are denied. Managed
              roles replace upstream group assignments, without inheriting other
              roles.
            </p>
            <RolePolicies />
            <PermissionCheck />
            <div className="mt-4 rounded-[10px] border border-primary-line bg-primary-soft px-3.5 py-3 text-[12.5px] leading-normal text-primary-ink xl:mt-auto">
              Identity and audit data is installation-wide, independent of the
              selected environment. Selecting an environment never changes your
              sign-in provider.
            </div>
          </aside>
        </div>
      </SettingsFrame>
    </RoleCatalogContext.Provider>
  )
}

type Invitation = Awaited<
  ReturnType<typeof getAdminIdentity>
>['invitations'][number]

/** People who can sign in, then the ones who were asked and have not come yet. */
function PeopleTable({
  members,
  invitations,
  onDone,
}: {
  members: Array<AdminMember>
  invitations: Array<Invitation>
  onDone: () => void
}) {
  const [editing, setEditing] = React.useState<string>()
  const edited = members.find((member) => member.subject === editing)
  const people = [
    ...members.map((member) => ({
      key: member.subject,
      name: member.email ?? member.subject,
      initials: (member.email ?? member.subject).slice(0, 2).toUpperCase(),
      type: member.principal_type,
      roles: (
        <Button
          variant="outline"
          size="sm"
          aria-label={`Edit roles for ${member.email ?? member.subject}`}
          onClick={() => setEditing(member.subject)}
        >
          {member.roles.join(', ')}
        </Button>
      ),
      status: (
        <Badge variant={member.active ? 'ok' : 'neutral'}>
          {member.active ? 'Active' : 'Inactive'}
        </Badge>
      ),
      updated: formatDate(member.updated_at),
    })),
    ...invitations.map((invite) => ({
      key: invite.invitation_id,
      name: invite.email,
      initials: '··',
      type: 'Invitation',
      roles: invite.roles.join(', '),
      status: <Badge variant="warn">Pending</Badge>,
      updated: `Expires ${formatDate(invite.expires_at)}`,
    })),
  ]
  return (
    <>
      <DataTable
        label="People"
        stacks
        rows={people}
        rowKey={(person) => person.key}
        empty="No members or invitations."
        columns={[
          {
            key: 'identity',
            head: 'Identity',
            title: (person) => person.key,
            className: 'max-lg:w-full',
            cell: (person) => (
              <span className="flex min-w-0 items-center gap-2.5">
                <Avatar initials={person.initials} size="sm" />
                <span className="truncate">{person.name}</span>
              </span>
            ),
          },
          {
            key: 'type',
            head: 'Type',
            width: '110px',
            className: 'text-muted-foreground',
            cell: (person) => person.type,
          },
          {
            key: 'roles',
            head: 'Roles',
            width: '180px',
            cell: (person) => person.roles,
          },
          {
            key: 'status',
            head: 'Status',
            width: '100px',
            cell: (person) => person.status,
          },
          {
            key: 'updated',
            head: 'Updated',
            width: '170px',
            className: 'text-muted-foreground',
            cell: (person) => person.updated,
          },
        ]}
      />
      {edited ? (
        <MemberRoleEditor
          member={edited}
          onCancel={() => setEditing(undefined)}
          onDone={() => {
            setEditing(undefined)
            onDone()
          }}
        />
      ) : null}
    </>
  )
}

function MemberRoleEditor({
  member,
  onCancel,
  onDone,
}: {
  member: AdminMember
  onCancel: () => void
  onDone: () => void
}) {
  const roleOptions = useRoleOptions()
  const [selected, setSelected] = React.useState(member.roles)
  const [review, setReview] = React.useState(false)
  if (review)
    return (
      <ConfirmAction
        title={`Review roles for ${member.email ?? member.subject}`}
        submitLabel="Approve change"
        onCancel={() => setReview(false)}
        details={
          <>
            <p>Installation-wide replacement at version {member.version}.</p>
            <p>
              Before: {member.roles.join(', ')}
              <br />
              After: {selected.join(', ')}
            </p>
            <RolePolicies selected={selected} />
          </>
        }
        onSubmit={(justification, operationId) =>
          changeMemberRoles({
            data: {
              subject: member.subject,
              expectedVersion: member.version,
              roles: selected,
              email: member.email,
              principalType:
                member.principal_type === 'platform'
                  ? 'platform'
                  : member.principal_type === 'service'
                    ? 'service'
                    : 'user',
              active: member.active,
              justification,
              confirmed: true,
              operationId,
            },
          }).then(() => {
            onDone()
          })
        }
      />
    )
  return (
    <Dialog
      open
      onOpenChange={(value) => {
        if (!value) onCancel()
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            Edit roles for {member.email ?? member.subject}
          </DialogTitle>
        </DialogHeader>
        <DialogBody>
          <p>
            Select the complete role set. Existing roles stay selected until you
            remove them.
          </p>
          {roleOptions.map(({ value, label }) => (
            <CheckLine
              key={value}
              checked={selected.includes(value)}
              onCheckedChange={(checked) =>
                setSelected(
                  checked === true
                    ? [...selected, value]
                    : selected.filter((role) => role !== value),
                )
              }
            >
              {label}
            </CheckLine>
          ))}
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={onCancel}>
            Cancel
          </Button>
          <Button
            disabled={selected.length === 0}
            onClick={() => setReview(true)}
          >
            Review assignment
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function InviteButton({ onDone }: { onDone: () => void }) {
  const roleOptions = useRoleOptions()
  const [open, setOpen] = React.useState(false)
  const [email, setEmail] = React.useState('')
  const [role, setRole] = React.useState<AdminRole>('viewer')
  const [justification, setJustification] = React.useState('')
  const [confirmed, setConfirmed] = React.useState(false)
  const [token, setToken] = React.useState<string | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  const operationId = React.useRef(crypto.randomUUID())
  return (
    <Popover
      open={open}
      onOpenChange={(value) => {
        if (busy) return
        setOpen(value)
        if (!value) {
          setToken(null)
          operationId.current = crypto.randomUUID()
        }
      }}
    >
      <PopoverTrigger className={cn(buttonVariants(), 'h-10 lg:h-8')}>
        <PlusIcon /> Invite people
      </PopoverTrigger>
      <PopoverContent
        align="end"
        className="w-[min(360px,calc(100vw-2rem))] p-4"
      >
        {token ? (
          <div className="flex flex-col gap-3">
            <p className="m-0 text-sm font-medium">
              Copy the invitation token now
            </p>
            <p className="m-0 text-xs text-muted-foreground">
              Send it securely to the invitee. It will not be shown again.
            </p>
            <Input
              readOnly
              value={token}
              aria-label="Invitation token"
              onFocus={(event) => event.currentTarget.select()}
            />
            <Button onClick={() => setOpen(false)}>Done</Button>
          </div>
        ) : (
          <form
            className="flex flex-col gap-3"
            onSubmit={async (event) => {
              event.preventDefault()
              if (busy) return
              setBusy(true)
              setError(null)
              try {
                const result = await createInvitation({
                  data: {
                    email,
                    roles: [role],
                    justification,
                    confirmed: true,
                    operationId: operationId.current,
                  },
                })
                setToken(result.token)
                setEmail('')
                setJustification('')
                setConfirmed(false)
                onDone()
              } catch (cause) {
                setError(message(cause))
              } finally {
                setBusy(false)
              }
            }}
          >
            <Field>
              <FieldLabel>Email</FieldLabel>
              <Input
                type="email"
                required
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </Field>
            <label className="text-[13.5px] font-medium">
              Role
              <Select
                value={role}
                onValueChange={setRole}
                options={roleOptions.filter(
                  (option) => option.value !== 'service',
                )}
              />
            </label>
            <ApprovalFields
              justification={justification}
              setJustification={setJustification}
              confirmed={confirmed}
              setConfirmed={setConfirmed}
            />
            {error ? <ErrorText text={error} /> : null}
            <Button
              type="submit"
              disabled={busy || !confirmed || !justification.trim()}
              className="self-end"
            >
              {busy ? 'Creating…' : 'Create signed invite'}
            </Button>
          </form>
        )}
      </PopoverContent>
    </Popover>
  )
}

function ServiceAccountButton({ onDone }: { onDone: () => void }) {
  const roleOptions = useRoleOptions()
  const [open, setOpen] = React.useState(false)
  const [name, setName] = React.useState('')
  const [role, setRole] = React.useState<AdminRole>('viewer')
  const [justification, setJustification] = React.useState('')
  const [confirmed, setConfirmed] = React.useState(false)
  const [token, setToken] = React.useState<string | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  const operationId = React.useRef(crypto.randomUUID())
  return (
    <Popover
      open={open}
      onOpenChange={(value) => {
        if (busy) return
        setOpen(value)
        if (!value) {
          setToken(null)
          operationId.current = crypto.randomUUID()
        }
      }}
    >
      <PopoverTrigger
        className={cn(
          buttonVariants({ variant: 'outline', size: 'sm' }),
          'h-10 sm:ml-auto md:h-7',
        )}
      >
        New service account
      </PopoverTrigger>
      <PopoverContent
        align="end"
        className="w-[min(380px,calc(100vw-2rem))] p-4"
      >
        {token ? (
          <div className="flex flex-col gap-3">
            <p className="m-0 text-sm font-medium">Copy this token now</p>
            <p className="m-0 text-xs text-muted-foreground">
              It will not be shown again.
            </p>
            <Input
              readOnly
              value={token}
              aria-label="New service account token"
              onFocus={(event) => event.currentTarget.select()}
            />
            <Button onClick={() => setOpen(false)}>Done</Button>
          </div>
        ) : (
          <form
            className="flex flex-col gap-3"
            onSubmit={async (event) => {
              event.preventDefault()
              if (busy) return
              setBusy(true)
              setError(null)
              try {
                const result = await createServiceAccount({
                  data: {
                    name,
                    roles: [role],
                    justification,
                    confirmed: true,
                    operationId: operationId.current,
                  },
                })
                setToken(result.token)
                onDone()
              } catch (cause) {
                setError(message(cause))
              } finally {
                setBusy(false)
              }
            }}
          >
            <Field>
              <FieldLabel>Name</FieldLabel>
              <Input
                required
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </Field>
            <label className="text-[13.5px] font-medium">
              Role
              <Select
                value={role}
                onValueChange={setRole}
                options={roleOptions}
              />
            </label>
            <ApprovalFields
              justification={justification}
              setJustification={setJustification}
              confirmed={confirmed}
              setConfirmed={setConfirmed}
            />
            {error ? <ErrorText text={error} /> : null}
            <Button
              type="submit"
              disabled={busy || !confirmed || !justification.trim()}
              className="self-end"
            >
              {busy ? 'Creating…' : 'Create and show token'}
            </Button>
          </form>
        )}
      </PopoverContent>
    </Popover>
  )
}

function RevokeServiceAccount({
  account,
  onDone,
}: {
  account: AdminServiceAccount
  onDone: () => void
}) {
  const [open, setOpen] = React.useState(false)
  return (
    <>
      <Button variant="outline" size="sm" onClick={() => setOpen(true)}>
        Revoke
      </Button>
      {open ? (
        <ConfirmAction
          title={`Revoke ${account.name}`}
          submitLabel="Revoke account"
          onCancel={() => setOpen(false)}
          onSubmit={(justification, operationId) =>
            revokeServiceAccount({
              data: {
                subject: account.subject,
                expectedVersion: account.version,
                justification,
                confirmed: true,
                operationId,
              },
            }).then(() => {
              setOpen(false)
              onDone()
            })
          }
        />
      ) : null}
    </>
  )
}

function ConfirmAction({
  title,
  details,
  submitLabel,
  onCancel,
  onSubmit,
}: {
  title: string
  details?: React.ReactNode
  submitLabel: string
  onCancel: () => void
  onSubmit: (justification: string, operationId: string) => Promise<unknown>
}) {
  const [justification, setJustification] = React.useState('')
  const [confirmed, setConfirmed] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  const operationId = React.useRef(crypto.randomUUID())
  return (
    <Dialog
      open
      onOpenChange={(value) => {
        if (!value && !busy) onCancel()
      }}
    >
      <DialogContent>
        <form
          className="flex min-h-0 flex-col"
          onSubmit={async (event) => {
            event.preventDefault()
            if (busy) return
            setBusy(true)
            setError(null)
            try {
              await onSubmit(justification, operationId.current)
            } catch (cause) {
              setError(message(cause))
              setBusy(false)
            }
          }}
        >
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
          </DialogHeader>
          <DialogBody>
            {details}
            <ApprovalFields
              justification={justification}
              setJustification={setJustification}
              confirmed={confirmed}
              setConfirmed={setConfirmed}
            />
            {error ? <ErrorText text={error} /> : null}
          </DialogBody>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={onCancel}
              disabled={busy}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={busy || !confirmed || !justification.trim()}
            >
              {busy ? 'Working…' : submitLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function ApprovalFields({
  justification,
  setJustification,
  confirmed,
  setConfirmed,
}: {
  justification: string
  setJustification: (value: string) => void
  confirmed: boolean
  setConfirmed: (value: boolean) => void
}) {
  return (
    <>
      <Field>
        <FieldLabel>Justification</FieldLabel>
        <Textarea
          required
          maxLength={4000}
          value={justification}
          onChange={(event) => setJustification(event.target.value)}
          rows={3}
        />
      </Field>
      <CheckLine
        checked={confirmed}
        onCheckedChange={(value) => setConfirmed(value === true)}
      >
        I confirm this administrative action and understand it will be signed
        and audited.
      </CheckLine>
    </>
  )
}
function RolePolicies({ selected }: { selected?: Array<AdminRole> }) {
  const catalog = React.useContext(RoleCatalogContext)
  return (
    <div className="flex flex-col gap-2 text-xs">
      {catalog.policy_status === 'unavailable' ? (
        <p className="text-xs text-muted-foreground">
          Policy catalog unavailable for this authorization backend. Assignments
          remain supported; ask your administrator to inspect that backend's
          effective policy.
        </p>
      ) : null}
      {catalog.items
        .filter((role) => !selected || selected.includes(role.name))
        .map((role) => (
          <details key={role.name} className="border-b border-line-soft py-2">
            <summary className="cursor-pointer font-medium">
              {role.name} ·{' '}
              {catalog.policy_status === 'available'
                ? `${role.policies.length} candidate rules`
                : 'policies unavailable'}
            </summary>
            {role.policies.map((policy) => (
              <p
                key={policy.policy_id}
                className="break-words text-muted-foreground"
              >
                {policy.effect} {policy.action} on {policy.resource_type}:
                {policy.resource_id_pattern}
                {policy.principal_attribute_names.length +
                  policy.resource_attribute_names.length >
                0
                  ? ' (additional attribute conditions required)'
                  : ''}
              </p>
            ))}
            {catalog.policy_status === 'available' &&
            role.policies.length === 0 ? (
              <p>No candidate rules. This role alone grants no access.</p>
            ) : null}
          </details>
        ))}
    </div>
  )
}
function PermissionCheck() {
  const [result, setResult] = React.useState<string | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  return (
    <details className="my-4 text-xs">
      <summary className="cursor-pointer font-medium">
        Check my effective access
      </summary>
      <p>
        Evaluates your current session for this resource identity without
        resource attributes. This is not another member's access or approval to
        perform an operation. Operations still check their full resource
        context.
      </p>
      <form
        className="flex flex-col gap-2"
        onChange={() => setResult(null)}
        onSubmit={async (event) => {
          event.preventDefault()
          if (busy) return
          const values = new FormData(event.currentTarget)
          setBusy(true)
          setError(null)
          setResult(null)
          try {
            const permission = await checkMyPermission({
              data: {
                action: String(values.get('action')),
                resourceType: String(values.get('resourceType')),
                resourceId: String(values.get('resourceId')),
              },
            })
            setResult(
              `${permission.allowed ? 'Allowed' : 'Denied'} for this context${permission.reason_code ? ` (${permission.reason_code})` : ''}.`,
            )
          } catch (cause) {
            setError(message(cause))
          } finally {
            setBusy(false)
          }
        }}
      >
        <label>
          Action
          <Input name="action" required placeholder="dataset.query" />
        </label>
        <label>
          Resource type
          <Input name="resourceType" required placeholder="dataset" />
        </label>
        <label>
          Resource ID
          <Input name="resourceId" required placeholder="sales.orders" />
        </label>
        <Button type="submit" disabled={busy}>
          {busy ? 'Checking…' : 'Check access'}
        </Button>
        {result ? <p role="status">{result}</p> : null}
        {error ? <ErrorText text={error} /> : null}
      </form>
    </details>
  )
}
function ErrorText({ text }: { text: string }) {
  return (
    <p role="alert" className="m-0 text-[13px] text-bad-ink">
      {text}
    </p>
  )
}
function message(error: unknown) {
  return error instanceof Error
    ? error.message
    : 'The action could not be completed.'
}
function formatDate(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleDateString('en-GB')
}
