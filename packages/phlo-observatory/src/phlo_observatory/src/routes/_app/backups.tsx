/** How far back this lakehouse can go, and going back. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { z } from 'zod'
import { BackupDialog } from '@/components/host/backup-changes'
import { BackupPane } from '@/components/host/backup-pane'
import { ListTop } from '@/components/host/list-top'
import { NotSeen } from '@/components/host/not-seen'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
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
import {
  dailyAt,
  headline,
  isElsewhere,
  kept,
  standing,
  taken,
  trouble,
  why,
} from '@/lib/backups'
import { getBackups } from '@/lib/data/api/backups'
import { getHostJobs } from '@/lib/data/api/host'
import { markOf } from '@/lib/marks'
import { useTimeZone } from '@/lib/time'
import { usePick } from '@/lib/use-pick'
import { useRefresh } from '@/lib/use-refresh'
import { counted, memory, sentence } from '@/lib/words'
import type { BackupAsk } from '@/components/host/backup-changes'
import type { Backups, BackupsLook } from '@/lib/data/api/backups'

export const Route = createFileRoute('/_app/backups')({
  validateSearch: z.object({
    /** The backup beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps: { env } }) => {
    const [look, host] = await Promise.all([
      getBackups({ data: { env } }),
      getHostJobs({ data: { env } }).catch(() => null),
    ])
    return { look, host, now: new Date().toISOString() }
  },
  head: () => ({ meta: [{ title: 'Backups · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: BackupsPage,
})

type Shown = {
  zone: string
  now: string
  onAsk: (ask: BackupAsk) => void
}

function BackupsPage() {
  const { look, host, now } = Route.useLoaderData()
  const { env } = Route.useSearch()
  const router = useRouter()
  const zone = useTimeZone()
  const [ask, setAsk] = React.useState<BackupAsk | null>(null)
  const found = look?.result ?? null
  useRefresh(look?.looking ? 2 : 30, look !== null && ask === null)
  return (
    <>
      <Header found={found} onAsk={setAsk} />
      {look && found ? (
        <Found
          found={found}
          above={<ListTop look={look} host={host} />}
          zone={zone}
          now={now}
          onAsk={setAsk}
        />
      ) : (
        <PageBody>
          <Nothing look={look} />
        </PageBody>
      )}
      {ask && found ? (
        <BackupDialog
          env={env}
          ask={ask}
          found={found}
          zone={zone}
          helperRuns={look?.helper.running ?? false}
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
  onAsk,
}: {
  found: Backups | null
  onAsk: (ask: BackupAsk) => void
}) {
  const count = found?.backups.length
  return (
    <PageHeader
      title="Backups"
      meta={count ? counted(count, 'backup') : undefined}
      actions={
        found ? (
          <Button
            onClick={({ currentTarget: from }) =>
              onAsk({ what: 'create', from })
            }
          >
            Back up now
          </Button>
        ) : null
      }
    />
  )
}

function Nothing({ look }: { look: BackupsLook | null }) {
  if (!look)
    return (
      <EmptyState title="Only admins see the backups">
        A backup holds every table and every password of this lakehouse.
      </EmptyState>
    )
  return <NotSeen what="the backups" look={look} />
}

const shownFirst = 30

function Found({
  found,
  above,
  ...shown
}: Shown & { found: Backups; above: React.ReactNode }) {
  const { pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const [all, setAll] = React.useState(false)
  const { zone, now, onAsk } = shown
  const { title, more } = headline(found, zone, now)
  const { backups } = found
  const older = backups.length - shownFirst
  const picking = usePicked(backups, (one) => one.backup_id, pick, open)
  return (
    <Split
      name="backups"
      picked={pick !== undefined}
      list={
        <>
          {above}
          <ListPad>
            <p className="m-0 text-[13px] font-medium">{title}</p>
            <Said>{more}</Said>
          </ListPad>
          {backups.length ? <ListStrip title="Newest first" /> : null}
          <PickLines label="Backups">
            {(all ? backups : backups.slice(0, shownFirst)).map((backup) => (
              <PickLine
                key={backup.backup_id}
                mark={
                  <StateMark tone={markOf(standing(backup, zone, now).tone)} />
                }
                title={taken(backup, zone, now)}
                when={
                  backup.size_bytes
                    ? memory(backup.size_bytes, null)
                    : undefined
                }
                picked={backup.backup_id === picking.id}
                onPick={() => open(backup.backup_id)}
              >
                {backup.readable ? why(backup.reason) : 'It cannot be read'}
              </PickLine>
            ))}
          </PickLines>
          {older > 0 && !all ? (
            <ListPad>
              <Button variant="ghost" size="sm" onClick={() => setAll(true)}>
                Show {counted(older, 'older one')}
              </Button>
            </ListPad>
          ) : null}
          <ListStrip title="From now on" />
          <Timed found={found} {...shown} />
          <Copies found={found} onAsk={onAsk} />
        </>
      }
      detail={
        picking.row ? (
          <BackupPane
            key={picking.row.backup_id}
            backup={picking.row}
            previous={picking.previous}
            next={picking.next}
            onBack={back}
            {...shown}
          />
        ) : pick ? (
          <ListPad>
            <BackToList onBack={back} />
            <EmptyState title="Nothing to show">
              This backup is not there any more.
            </EmptyState>
          </ListPad>
        ) : undefined
      }
    />
  )
}

function Timed({ found, zone, now, onAsk }: Shown & { found: Backups }) {
  const { schedule } = found
  const cannot = schedule.why_not
  const at = dailyAt(schedule.schedule)
  const elsewhere = isElsewhere(schedule)
  const wrong = elsewhere ? null : trouble(schedule, zone, now)
  return (
    <Block
      title={
        schedule.state === 'off'
          ? 'No backups by themselves'
          : at
            ? `Every day at ${at}`
            : `On the schedule ${schedule.schedule}`
      }
    >
      {wrong ? <Said tone="bad">{wrong}</Said> : null}
      <p className="m-0 mb-2 text-text-2">
        {schedule.state === 'off'
          ? 'Have phlo make one every day, and you only lose a day when something goes wrong.'
          : `${kept(found)} The computer has to be on at that time.`}
      </p>
      {elsewhere ? (
        <Said tone="warn" className="mb-2">
          The project has this schedule, but this computer does not run it. That
          is fine when another one does, such as your server.
        </Said>
      ) : null}
      {cannot ? (
        <Said tone="warn" className="mb-2">
          {sentence(cannot)}.
        </Said>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button
          variant="outline"
          disabled={cannot !== null}
          onClick={() => onAsk({ what: 'plan' })}
        >
          {schedule.state === 'off'
            ? 'Back up every day'
            : elsewhere
              ? 'Back up here too'
              : 'Change this'}
        </Button>
        {schedule.state === 'off' || elsewhere ? null : (
          <Button variant="ghost" onClick={() => onAsk({ what: 'unplan' })}>
            Stop it
          </Button>
        )}
      </div>
    </Block>
  )
}

function Copies({
  found: { remote },
  onAsk,
}: {
  found: Backups
  onAsk: (ask: BackupAsk) => void
}) {
  return (
    <Block
      title={
        remote ? `A copy goes to ${remote.bucket}` : 'Only on this computer'
      }
    >
      <p className="m-0 mb-2 text-text-2">
        {remote
          ? `At ${remote.endpoint}. ${
              remote.locked_days
                ? `Each copy is locked for ${counted(remote.locked_days, 'day')}.`
                : 'Anyone with the keys can delete a copy.'
            }`
          : 'If its disk breaks, the backups go with it. Send a copy to a bucket somewhere else too.'}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" onClick={() => onAsk({ what: 'send' })}>
          {remote ? 'Change this' : 'Choose a bucket'}
        </Button>
        {remote ? (
          <Button variant="ghost" onClick={() => onAsk({ what: 'unsend' })}>
            Stop sending them
          </Button>
        ) : null}
      </div>
    </Block>
  )
}
