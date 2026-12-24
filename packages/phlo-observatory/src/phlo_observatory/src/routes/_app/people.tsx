/** Who can get in, and what each of them can do. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { z } from 'zod'
import { AccessDialog } from '@/components/access/access-dialog'
import {
  InvitePane,
  PersonPane,
  RolePane,
} from '@/components/access/access-pane'
import { CheckAccess } from '@/components/access/check-access'
import { CommandLine } from '@/components/activity/command-line'
import { AdminsOnly } from '@/components/host/admins-only'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { Fold } from '@/components/ui/fold'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import {
  BackToList,
  ListPad,
  ListStrip,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { everyone, inShort, roleName, rolesInWords, whyNot } from '@/lib/access'
import { getAdminIdentity } from '@/lib/data/api/admin'
import { moment, useTimeZone } from '@/lib/time'
import { usePick } from '@/lib/use-pick'
import { counted } from '@/lib/words'
import type { AccessAsk } from '@/components/access/access-dialog'
import type { Person } from '@/lib/access'
import type {
  AdminAccess,
  AdminInvitation,
  AdminRoleView,
} from '@/lib/data/api/admin'

export const Route = createFileRoute('/_app/people')({
  validateSearch: z.object({
    /** The one beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loader: async () => ({
    access: await getAdminIdentity(),
    now: new Date().toISOString(),
  }),
  head: () => ({ meta: [{ title: 'People and access · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: PeoplePage,
})

type Row =
  | { id: string; person: Person }
  | { id: string; invite: AdminInvitation }
  | { id: string; role: AdminRoleView }

type Group = { key: string; title: string; empty?: string; rows: Array<Row> }

function grouped(access: AdminAccess, people: Array<Person>): Array<Group> {
  const rowsOf = (program: boolean) =>
    people
      .filter((person) => person.program === program)
      // Those who can get in come first.
      .sort((left, right) => Number(right.active) - Number(left.active))
      .map((person): Row => ({ id: person.id, person }))
  const invited = access.invitations
    .filter(({ status }) => status === 'pending')
    .map((invite): Row => ({ id: `invite:${invite.invitation_id}`, invite }))
  return [
    {
      key: 'people',
      title: 'People',
      empty: 'Nobody has a role by name yet.',
      rows: rowsOf(false),
    },
    ...(invited.length
      ? [{ key: 'invited', title: 'Invited', rows: invited }]
      : []),
    {
      key: 'programs',
      title: 'Programs',
      empty: 'No program has a token of its own yet.',
      rows: rowsOf(true),
    },
    {
      key: 'roles',
      title: 'Roles',
      rows: access.roleCatalog.items.map((role) => ({
        id: `role:${role.name}`,
        role,
      })),
    },
  ]
}

function PeoplePage() {
  const { access, now } = Route.useLoaderData()
  return access ? (
    <Everyone access={access} now={now} />
  ) : (
    <AdminsOnly page="People and access" title="Only admins see who has access">
      Your own role is under your name. Ask an admin if you need another.
    </AdminsOnly>
  )
}

function Everyone({ access, now }: { access: AdminAccess; now: string }) {
  const router = useRouter()
  const [ask, setAsk] = React.useState<AccessAsk | null>(null)
  const people = everyone(access)
  const can = access.roleCatalog.changes === 'possible'
  return (
    <>
      <PageHeader
        title="People and access"
        meta={
          access.roleCatalog.changes === 'no_sign_in'
            ? 'Nobody has to sign in'
            : `${counted(people.filter(({ active, program }) => active && !program).length, 'person', 'people')} by name`
        }
        actions={
          <>
            <Button
              variant="outline"
              disabled={!can}
              onClick={() => setAsk({ what: 'program' })}
            >
              Let a program in
            </Button>
            <Button disabled={!can} onClick={() => setAsk({ what: 'invite' })}>
              Invite someone
            </Button>
          </>
        }
      />
      <Listing access={access} people={people} now={now} onAsk={setAsk} />
      {ask ? (
        <AccessDialog
          ask={ask}
          catalog={access.roleCatalog}
          onClose={() => setAsk(null)}
          onDone={() => void router.invalidate()}
        />
      ) : null}
    </>
  )
}

function Listing({
  access,
  people,
  now,
  onAsk,
}: {
  access: AdminAccess
  people: Array<Person>
  now: string
  onAsk: (ask: AccessAsk) => void
}) {
  const { pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const groups = grouped(access, people)
  const picking = usePicked(
    groups.flatMap(({ rows }) => rows),
    ({ id }) => id,
    pick,
    open,
  )
  const catalog = access.roleCatalog
  return (
    <Split
      picked={pick !== undefined}
      list={
        <>
          <Standing changes={catalog.changes} />
          {groups.map(({ key, title, rows, empty }) => (
            <React.Fragment key={key}>
              <ListStrip title={title}>{rows.length}</ListStrip>
              {rows.length ? (
                <PickLines label={title}>
                  {rows.map((row) => (
                    <AccessLine
                      key={row.id}
                      row={row}
                      now={now}
                      known={catalog.policy_status === 'available'}
                      picked={row.id === picking.id}
                      onPick={() => open(row.id)}
                    />
                  ))}
                </PickLines>
              ) : (
                <ListPad className="text-[13px] text-text-2">{empty}</ListPad>
              )}
            </React.Fragment>
          ))}
          <ListPad>
            <Fold title="Check one thing for yourself">
              <CheckAccess />
            </Fold>
          </ListPad>
        </>
      }
      detail={
        picking.row ? (
          <Detail
            key={picking.row.id}
            row={picking.row}
            people={people}
            catalog={catalog}
            now={now}
            previous={picking.previous}
            next={picking.next}
            onBack={back}
            onAsk={onAsk}
            onOpen={open}
          />
        ) : (
          <ListPad>
            <BackToList onBack={back} />
            <EmptyState title="Nothing to show">
              They are not here anymore.
            </EmptyState>
          </ListPad>
        )
      }
    />
  )
}

/** What keeps anyone from getting a role here, and what to do about it. */
function Standing({
  changes,
}: {
  changes: AdminAccess['roleCatalog']['changes']
}) {
  const why = whyNot(changes)
  if (!why) return null
  return (
    <Notice
      tone={changes === 'no_sign_in' ? 'info' : 'warn'}
      strip
      className="border-t-0"
    >
      {why}
      {changes === 'no_sign_in' ? (
        <Fold title="Ask people to sign in" className="mt-1">
          <p className="m-0 mb-2">
            In the project’s folder on the lakehouse’s computer. This makes a
            plan and says how to go through with it:
          </p>
          <CommandLine command="phlo services upgrade --auth --output upgrade-plan.json" />
        </Fold>
      ) : null}
    </Notice>
  )
}

function AccessLine({
  row,
  now,
  known,
  ...line
}: {
  row: Row
  now: string
  known: boolean
  picked: boolean
  onPick: () => void
}) {
  const zone = useTimeZone()
  if ('person' in row) {
    const { person } = row
    return (
      <PickLine
        mark={<StateMark tone={person.active ? 'ok' : 'none'} />}
        title={person.name}
        {...line}
      >
        {person.active ? rolesInWords(person.roles) : 'Cannot get in anymore'}
      </PickLine>
    )
  }
  if ('invite' in row) {
    const { invite } = row
    const over = Date.parse(invite.expires_at) <= Date.parse(now)
    return (
      <PickLine
        mark={<StateMark tone={over ? 'none' : 'now'} />}
        title={invite.email}
        {...line}
      >
        {rolesInWords(invite.roles)}
        {over
          ? ', did not come in time'
          : `, until ${moment(invite.expires_at, zone, now)}`}
      </PickLine>
    )
  }
  return (
    <PickLine
      mark={<StateMark tone={row.role.policies.length ? 'ok' : 'none'} />}
      title={roleName(row.role.name)}
      {...line}
    >
      {inShort(row.role, known)}
    </PickLine>
  )
}

function Detail({
  row,
  people,
  ...shown
}: {
  row: Row
  people: Array<Person>
} & Omit<React.ComponentProps<typeof PersonPane>, 'person'>) {
  if ('person' in row) return <PersonPane person={row.person} {...shown} />
  if ('invite' in row) return <InvitePane invite={row.invite} {...shown} />
  return <RolePane role={row.role} people={people} {...shown} />
}
