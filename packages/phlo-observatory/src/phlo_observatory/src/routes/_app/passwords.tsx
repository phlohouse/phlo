/** The passwords and keys of the lakehouse: what each is for, how old it is, and new ones. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { z } from 'zod'
import { CommandLine } from '@/components/activity/command-line'
import { ListTop } from '@/components/host/list-top'
import { NotSeen } from '@/components/host/not-seen'
import { SecretDialog } from '@/components/host/secret-changes'
import { SecretPane } from '@/components/host/secret-pane'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { Fold } from '@/components/ui/fold'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import {
  BackToList,
  Block,
  ListPad,
  ListStrip,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { getHostJobs } from '@/lib/data/api/host'
import { getSecrets } from '@/lib/data/api/secrets'
import {
  age,
  grouped,
  isOld,
  markFor,
  swappable,
  whereKept,
  whoReads,
} from '@/lib/secrets'
import { usePick } from '@/lib/use-pick'
import { useRefresh } from '@/lib/use-refresh'
import { counted, sentence } from '@/lib/words'
import type { SecretAsk } from '@/components/host/secret-changes'
import type { Secrets, SecretsLook } from '@/lib/data/api/secrets'

export const Route = createFileRoute('/_app/passwords')({
  validateSearch: z.object({
    /** The one beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps: { env } }) => {
    const [look, host] = await Promise.all([
      getSecrets({ data: { env } }),
      getHostJobs({ data: { env } }).catch(() => null),
    ])
    return { look, host, now: new Date().toISOString() }
  },
  head: () => ({ meta: [{ title: 'Passwords and keys · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: PasswordsPage,
})

type Shown = {
  helperRuns: boolean
  onAsk: (ask: SecretAsk) => void
}

function PasswordsPage() {
  const { look, host, now } = Route.useLoaderData()
  const { env } = Route.useSearch()
  const router = useRouter()
  const [ask, setAsk] = React.useState<SecretAsk | null>(null)
  const found = look?.result?.kept.readable ? look.result : null
  const helperRuns = look?.helper.running ?? false
  useRefresh(look?.looking ? 2 : 30, look !== null && ask === null)
  return (
    <>
      <Header found={found} now={now} helperRuns={helperRuns} onAsk={setAsk} />
      {look && found ? (
        <Listing
          found={found}
          above={<ListTop look={look} host={host} />}
          now={now}
          helperRuns={helperRuns}
          onAsk={setAsk}
        />
      ) : (
        <PageBody>
          <Nothing look={look} />
        </PageBody>
      )}
      {ask && found ? (
        <SecretDialog
          env={env}
          ask={ask}
          found={found}
          helperRuns={helperRuns}
          onClose={() => {
            setAsk(null)
            void router.invalidate()
          }}
          onDone={() => void router.invalidate()}
        />
      ) : null}
    </>
  )
}

function Header({
  found,
  now,
  helperRuns,
  onAsk,
}: Shown & { found: Secrets | null; now: string }) {
  if (!found) return <PageHeader title="Passwords and keys" />
  const can = swappable(found.secrets)
  const old = can.filter((secret) => isOld(secret, now))
  const secrets = old.length ? old : can
  const stopped = !helperRuns || found.blockers.length > 0
  return (
    <PageHeader
      title="Passwords and keys"
      meta={`${found.secrets.filter((one) => one.has_value).length} in use`}
      actions={
        <>
          {secrets.length ? (
            <Button
              variant="outline"
              disabled={stopped}
              onClick={() => onAsk({ what: 'swap', secrets })}
            >
              {old.length
                ? `Swap the ${counted(old.length, 'old one')}`
                : secrets.length === 1
                  ? 'Swap phlo’s'
                  : `Swap all ${secrets.length} of phlo’s`}
            </Button>
          ) : null}
          <Button disabled={!helperRuns} onClick={() => onAsk({ what: 'add' })}>
            Add a key
          </Button>
        </>
      }
    />
  )
}

function Nothing({ look }: { look: SecretsLook | null }) {
  if (!look)
    return (
      <EmptyState title="Only admins see the passwords and keys">
        Even they only see the names here, never a value.
      </EmptyState>
    )
  return look.result ? (
    <Notice tone="bad">
      The lakehouse’s computer cannot read the passwords.{' '}
      {look.result.kept.problem}
    </Notice>
  ) : (
    <NotSeen what="the passwords and keys" look={look} />
  )
}

function Listing({
  found,
  above,
  now,
  ...shown
}: Shown & { found: Secrets; above: React.ReactNode; now: string }) {
  const { env, pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const groups = grouped(found.secrets)
  const picking = usePicked(
    groups.flatMap(({ rows }) => rows),
    ({ name }) => name,
    pick,
    open,
  )
  return (
    <Split
      name="passwords"
      picked={pick !== undefined}
      list={
        <>
          {above}
          <Stopped found={found} {...shown} />
          <Kept found={found} {...shown} />
          {groups.map(({ key, title, rows }) => (
            <React.Fragment key={key}>
              <ListStrip title={title}>{rows.length}</ListStrip>
              <PickLines label={title}>
                {rows.map((secret) => (
                  <PickLine
                    key={secret.name}
                    mark={<StateMark tone={markFor(secret, now)} />}
                    title={secret.name}
                    when={secret.has_value ? age(secret, now) : undefined}
                    picked={secret.name === picking.id}
                    onPick={() => open(secret.name)}
                  >
                    {secret.description
                      ? sentence(secret.description)
                      : `Read by ${whoReads(secret)}`}
                  </PickLine>
                ))}
              </PickLines>
            </React.Fragment>
          ))}
        </>
      }
      detail={
        picking.row ? (
          <SecretPane
            key={picking.row.name}
            env={env}
            secret={picking.row}
            now={now}
            previous={picking.previous}
            next={picking.next}
            onBack={back}
            {...shown}
          />
        ) : pick ? (
          <ListPad>
            <BackToList onBack={back} />
            <EmptyState title="Nothing to show">
              There is no password or key called {pick} here.
            </EmptyState>
          </ListPad>
        ) : undefined
      }
    />
  )
}

/** A swap that was cut off, or something else that keeps phlo from starting one. */
function Stopped({ found, helperRuns, onAsk }: Shown & { found: Secrets }) {
  if (found.unfinished.length)
    return (
      <Notice tone="bad" strip className="flex flex-col items-start gap-2">
        <span>
          A swap was cut off. Put the old values back first, then swap again.
        </span>
        <Button
          variant="outline"
          disabled={!helperRuns}
          onClick={() => onAsk({ what: 'swap-back' })}
        >
          Put the old values back
        </Button>
      </Notice>
    )
  return found.blockers.map((blocker) => (
    <Notice key={blocker} tone="warn" strip>
      {blocker}
    </Notice>
  ))
}

function Kept({ found, helperRuns, onAsk }: Shown & { found: Secrets }) {
  const { title, more } = whereKept(found.kept)
  return (
    <Block title={title}>
      <p className="m-0 mb-2 text-text-2">{more}</p>
      {found.kept.form === 'plaintext' ? (
        <div className="flex flex-col items-start gap-2">
          <Button
            variant="outline"
            disabled={!helperRuns}
            onClick={() => onAsk({ what: 'encrypt' })}
          >
            Encrypt them
          </Button>
        </div>
      ) : null}
      {found.kept.form === 'provider' || !found.kept.vaults.length ? null : (
        <Fold title="Keep them in a vault instead" className="mt-2">
          <p className="m-0 mb-2 text-text-2">
            phlo can keep them in {found.kept.vaults.join(' or ')}, where your
            organisation runs one. That needs its address and a way in, on the
            lakehouse’s computer:
          </p>
          <CommandLine command="phlo secrets use --help" />
        </Fold>
      )}
    </Block>
  )
}
