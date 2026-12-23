/** What someone with these roles can do here, in words. */
import { Line, Lines } from '@/components/ui/split'
import { StateMark } from '@/components/ui/marks'
import { abilities } from '@/lib/access'
import type { AdminRoleView } from '@/lib/data/api/admin'

export function RoleAbilities({
  roles,
  only = false,
}: {
  /** Together: someone can do whatever one of them allows. */
  roles: Array<AdminRoleView>
  /** Leaves out what the role does not allow. */
  only?: boolean
}) {
  return (
    <Lines label="What it allows">
      {abilities({ policies: roles.flatMap(({ policies }) => policies) })
        .filter(({ can }) => can || !only)
        .map(({ what, can, where }) => (
          <Line
            key={what}
            mark={<StateMark tone={can ? 'ok' : 'none'} />}
            aside={can ? where : 'No'}
          >
            <span className={can ? undefined : 'text-muted-foreground'}>
              {what}
            </span>
          </Line>
        ))}
    </Lines>
  )
}
