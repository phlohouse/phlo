/** One of those who can get in, or one role: what it can do, and who decided that. */
import { RoleAbilities } from '@/components/access/role-abilities'
import { Button } from '@/components/ui/button'
import { FactStrip } from '@/components/ui/facts'
import { Fold } from '@/components/ui/fold'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import { Block, Line, Lines, ListPad, PickHeader } from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import { isEverybody, roleName, rolesInWords } from '@/lib/access'
import { moment, useTimeZone } from '@/lib/time'
import { counted } from '@/lib/words'
import type { Steps } from '@/components/activity/cause'
import type { AccessAsk } from '@/components/access/access-dialog'
import type { Person } from '@/lib/access'
import type {
  AdminAccess,
  AdminInvitation,
  AdminRoleView,
} from '@/lib/data/api/admin'

type Catalog = AdminAccess['roleCatalog']
type Shown = Steps & {
  catalog: Catalog
  now: string
  onAsk: (ask: AccessAsk) => void
  onOpen: (id: string) => void
}

export function PersonPane({
  person,
  catalog,
  now,
  onAsk,
  onOpen,
  ...steps
}: Shown & { person: Person }) {
  const zone = useTimeZone()
  const can = catalog.changes === 'possible'
  const everybody = isEverybody(person)
  return (
    <>
      <PickHeader
        mark={<StateMark tone={person.active ? 'ok' : 'none'} />}
        title={person.name}
        {...steps}
        actions={
          <PersonActions person={person} disabled={!can} onAsk={onAsk} />
        }
      >
        {everybody
          ? `Whoever opens a page here. phlo writes ${person.subject} where a name should be.`
          : person.program
            ? 'A program that uses the lakehouse.'
            : person.name === person.subject
              ? 'Someone who signs in.'
              : person.subject}
      </PickHeader>
      <FactStrip
        items={[
          ['Can get in', person.active ? 'Yes' : 'No'],
          [
            person.roles.length === 1 ? 'Role' : 'Roles',
            rolesInWords(person.roles),
          ],
          ['Decided in', person.from === 'here' ? 'Observatory' : 'roles.yaml'],
          [
            person.token ? 'Token made' : 'Last changed',
            person.since ? moment(person.since, zone, now) : 'In the file',
          ],
        ]}
      />
      {person.active ? (
        <Roles names={person.roles} catalog={catalog} onOpen={onOpen} />
      ) : (
        <Notice strip>
          {person.token
            ? 'Its token was taken back, so it cannot get in anymore.'
            : 'This account is switched off, so it cannot get in.'}
        </Notice>
      )}
    </>
  )
}

function PersonActions({
  person,
  disabled,
  onAsk,
}: {
  person: Person
  disabled: boolean
  onAsk: (ask: AccessAsk) => void
}) {
  if (isEverybody(person) || !person.active) return null
  // phlo gives a program its role together with its token.
  if (person.token)
    return (
      <Button
        variant="outline"
        disabled={disabled}
        onClick={() => onAsk({ what: 'revoke', person })}
      >
        Take back its token
      </Button>
    )
  return (
    <Button
      variant="outline"
      disabled={disabled}
      onClick={() => onAsk({ what: 'roles', person })}
    >
      Change the role
    </Button>
  )
}

/** What the roles of someone come to together, and the way to each of them. */
function Roles({
  names,
  catalog,
  onOpen,
}: {
  names: ReadonlyArray<string>
  catalog: Catalog
  onOpen: (id: string) => void
}) {
  const known = catalog.policy_status === 'available'
  const roles = catalog.items.filter(({ name }) => names.includes(name))
  return (
    <Block
      title="What they can do"
      aside={roles.map(({ name }) => (
        <Button
          key={name}
          variant="link"
          onClick={() => onOpen(`role:${name}`)}
        >
          {roleName(name)}
        </Button>
      ))}
    >
      {known && roles.some(({ policies }) => policies.length) ? (
        <RoleAbilities roles={roles} />
      ) : (
        <p className="m-0 text-text-2">
          {known
            ? 'Nothing yet: no rule in .phlo/authorization/policies.yaml is about their role.'
            : 'Something other than phlo decides that here, and does not say how.'}
        </p>
      )}
    </Block>
  )
}

export function InvitePane({
  invite,
  catalog,
  now,
  onAsk: _,
  onOpen,
  ...steps
}: Shown & { invite: AdminInvitation }) {
  const zone = useTimeZone()
  const over = Date.parse(invite.expires_at) <= Date.parse(now)
  return (
    <>
      <PickHeader
        mark={<StateMark tone={over ? 'none' : 'now'} />}
        title={invite.email}
        {...steps}
      >
        {over
          ? 'Did not come in time. Invite them again if they should.'
          : 'Was invited, and has not come yet.'}
      </PickHeader>
      <FactStrip
        items={[
          ['Will be', rolesInWords(invite.roles)],
          ['Invited by', invite.invited_by],
          ['Invited', moment(invite.created_at, zone, now)],
          [
            over ? 'Ran out' : 'Works until',
            moment(invite.expires_at, zone, now),
          ],
        ]}
      />
      <Roles names={invite.roles} catalog={catalog} onOpen={onOpen} />
    </>
  )
}

export function RolePane({
  role,
  people,
  catalog,
  now: _,
  onAsk: __,
  onOpen,
  ...steps
}: Shown & { role: AdminRoleView; people: Array<Person> }) {
  const known = catalog.policy_status === 'available'
  const having = people.filter(
    (person) => person.active && person.roles.includes(role.name),
  )
  return (
    <>
      <PickHeader
        mark={<StateMark tone={role.policies.length ? 'ok' : 'none'} />}
        title={roleName(role.name)}
        {...steps}
      >
        {role.description ??
          (known && !role.policies.length
            ? 'A name without rules yet, so it allows nothing by itself.'
            : 'A role. What it allows is up to your rules.')}
      </PickHeader>
      <Block title="What it allows">
        {known ? (
          <RoleAbilities roles={[role]} />
        ) : (
          <p className="m-0 text-text-2">
            Something other than phlo decides that here, and does not say how.
          </p>
        )}
      </Block>
      <Block title="Who has it">
        {having.length ? (
          <Lines label="Who has it">
            {having.map((person) => (
              <Line
                key={person.id}
                aside={person.program ? 'A program' : undefined}
              >
                <Button variant="link" onClick={() => onOpen(person.id)}>
                  {person.name}
                </Button>
              </Line>
            ))}
          </Lines>
        ) : (
          <p className="m-0 text-text-2">Nobody by name.</p>
        )}
        {role.groups.length && catalog.changes !== 'no_sign_in' ? (
          <p className="m-0 mt-1.5 text-text-2">
            Also everyone in the group {role.groups.join(' or ')} of your
            sign-in service, unless they have a role of their own here.
          </p>
        ) : null}
        {role.includes.length ? (
          <p className="m-0 mt-1.5 text-text-2">
            Whoever gets it in roles.yaml also gets{' '}
            {rolesInWords(role.includes)}.
          </p>
        ) : null}
      </Block>
      {known ? <Rules role={role} /> : null}
    </>
  )
}

function Rules({ role }: { role: AdminRoleView }) {
  return (
    <ListPad>
      <p className="m-0 mb-1 text-[13px] text-text-2">
        The rules are in .phlo/authorization/policies.yaml. Change them there.
      </p>
      {role.policies.length ? (
        <Fold title={counted(role.policies.length, 'rule')}>
          <DataTable
            label={`Rules of ${role.name}`}
            rows={role.policies}
            // Rules can share a name.
            rowKey={(rule, index) => `${rule.policy_id}-${index}`}
            columns={[
              {
                key: 'action',
                head: 'May do',
                kind: 'code',
                cell: (rule) => rule.action,
              },
              {
                key: 'type',
                head: 'To',
                kind: 'code',
                cell: (rule) => rule.resource_type,
              },
              {
                key: 'pattern',
                head: 'Which ones',
                kind: 'code',
                cell: (rule) =>
                  rule.principal_attribute_names.length +
                  rule.resource_attribute_names.length
                    ? `${rule.resource_id_pattern}, on conditions`
                    : rule.resource_id_pattern,
              },
            ]}
          />
        </Fold>
      ) : null}
    </ListPad>
  )
}
