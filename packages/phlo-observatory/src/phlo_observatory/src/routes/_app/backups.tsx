/** How far back this lakehouse can go, and going back. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { CommandLine } from '@/components/activity/command-line'
import { PageTitle, Panel } from '@/components/activity/panel'
import { BackupDialog } from '@/components/host/backup-changes'
import { GoingOn } from '@/components/host/going-on'
import { NotSeen, SeenBefore } from '@/components/host/not-seen'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Dot } from '@/components/phlo/status'
import { Button } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'
import { Said } from '@/components/ui/notice'
import { DataTable } from '@/components/ui/table'
import { dailyAt, headline, kept, trouble, why } from '@/lib/backups'
import { getBackups } from '@/lib/data/api/backups'
import { getHostJobs } from '@/lib/data/api/host'
import { moment, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { counted, memory } from '@/lib/words'
import type { BackupAsk } from '@/components/host/backup-changes'
import type { Column } from '@/components/ui/table'
import type { Backup, Backups, BackupsLook } from '@/lib/data/api/backups'

export const Route = createFileRoute('/_app/backups')({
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

function BackupsPage() {
  const { look, host, now } = Route.useLoaderData()
  const { env } = Route.useSearch()
  const router = useRouter()
  const zone = useTimeZone()
  const [ask, setAsk] = React.useState<BackupAsk | null>(null)
  const found = look?.result ?? null
  const canMake = found !== null && !found.not_possible
  useRefresh(look?.looking ? 2 : 30, look !== null && ask === null)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Lakehouse', to: '/services' }]}
        title="Backups"
        actions={
          canMake ? (
            <Button onClick={() => setAsk({ what: 'create' })}>
              Back up now
            </Button>
          ) : null
        }
      />
      <PageBody className="lg:px-8 lg:py-7">
        {ask ? null : <GoingOn jobs={host?.items} />}
        <Body look={look} zone={zone} now={now} onAsk={setAsk} />
      </PageBody>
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

function Body({
  look,
  ...rest
}: {
  look: BackupsLook | null
  zone: string
  now: string
  onAsk: (ask: BackupAsk) => void
}) {
  if (!look)
    return (
      <EmptyState title="Only admins see the backups">
        A backup holds every table and every password of this lakehouse.
      </EmptyState>
    )
  const { result } = look
  if (!result) return <NotSeen what="the backups" look={look} />
  if (result.not_possible) return <ByHand />
  return (
    <>
      <SeenBefore look={look} zone={rest.zone} />
      <Found found={result} {...rest} />
    </>
  )
}

/** A puddle: its data is ordinary files. */
function ByHand() {
  return (
    <>
      <PageTitle title="This lakehouse is a folder, so back up the folder">
        It runs without containers. Its tables, settings and passwords are
        ordinary files in the project’s folder. Stop phlo first, so that no file
        changes while you copy it, then start it again.
      </PageTitle>
      <Panel className="flex max-w-xl flex-col gap-2 p-5">
        <CommandLine command="phlo services stop" />
        <CommandLine command="cp -a . ../my-lakehouse-backup" />
        <CommandLine command="phlo services start" />
      </Panel>
    </>
  )
}

const shownFirst = 10

function Found({
  found,
  zone,
  now,
  onAsk,
}: {
  found: Backups
  zone: string
  now: string
  onAsk: (ask: BackupAsk) => void
}) {
  const [all, setAll] = React.useState(false)
  const { title, more } = headline(found, zone, now)
  const { backups } = found
  const older = backups.length - shownFirst
  return (
    <>
      <PageTitle title={title}>{more}</PageTitle>
      <DataTable
        label="Backups"
        rows={all ? backups : backups.slice(0, shownFirst)}
        rowKey={(backup) => backup.backup_id}
        columns={columns(zone, now, onAsk)}
        stacks
        empty="No backups yet."
        footer={
          older > 0 && !all ? (
            <Button variant="ghost" size="sm" onClick={() => setAll(true)}>
              Show {counted(older, 'older one')}
            </Button>
          ) : null
        }
      />
      <div className="grid gap-4 lg:grid-cols-2">
        <Timed found={found} zone={zone} now={now} onAsk={onAsk} />
        <Copies found={found} onAsk={onAsk} />
      </div>
    </>
  )
}

function columns(
  zone: string,
  now: string,
  onAsk: (ask: BackupAsk) => void,
): Array<Column<Backup>> {
  return [
    {
      key: 'taken',
      head: 'Taken',
      heads: true,
      width: '18%',
      cell: (backup) =>
        backup.created_at
          ? moment(backup.created_at, zone, now)
          : backup.backup_id,
      title: (backup) => backup.backup_id,
    },
    {
      key: 'why',
      head: 'Why',
      phone: 'line',
      wrap: true,
      cell: (backup) =>
        backup.readable ? why(backup.reason) : 'It cannot be read',
    },
    {
      key: 'size',
      head: 'Size',
      kind: 'number',
      width: '110px',
      cell: (backup) =>
        backup.size_bytes ? memory(backup.size_bytes, null) : '',
    },
    {
      key: 'phlo',
      head: 'phlo',
      kind: 'code',
      width: '110px',
      phone: 'hide',
      cell: (backup) => backup.phlo_version ?? '',
    },
    {
      key: 'checked',
      head: 'Checked',
      width: '22%',
      wrap: true,
      cell: (backup) => <Checked backup={backup} zone={zone} now={now} />,
    },
    {
      key: 'act',
      head: <span className="sr-only">Check and go back</span>,
      width: '180px',
      cell: (backup) =>
        backup.readable ? (
          <span className="flex items-center justify-end gap-2">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => onAsk({ what: 'check', backup })}
            >
              Check
            </Button>
            {backup.checked?.ok === false ? null : (
              <Button
                variant="outline"
                size="sm"
                onClick={() => onAsk({ what: 'restore', backup })}
              >
                Go back
              </Button>
            )}
          </span>
        ) : null,
    },
  ]
}

function Checked({
  backup: { checked },
  zone,
  now,
}: {
  backup: Backup
  zone: string
  now: string
}) {
  return (
    <span className="flex items-baseline gap-2">
      <Dot tone={checked ? (checked.ok ? 'ok' : 'bad') : 'neutral'} />
      <span className="min-w-0">
        {checked
          ? checked.ok
            ? `Whole, ${moment(checked.at, zone, now)}`
            : 'Damaged'
          : 'Not yet'}
        {checked && !checked.ok ? (
          <span className="block text-[12.5px] text-muted-foreground">
            {checked.problems[0]}
          </span>
        ) : null}
      </span>
    </span>
  )
}

function Timed({
  found,
  zone,
  now,
  onAsk,
}: {
  found: Backups
  zone: string
  now: string
  onAsk: (ask: BackupAsk) => void
}) {
  const { schedule } = found
  const at = dailyAt(schedule.schedule)
  const wrong = trouble(schedule, zone, now)
  return (
    <Panel className="flex flex-col items-start gap-2.5 p-5">
      <Heading level={2}>
        {schedule.state === 'off'
          ? 'No backups by themselves'
          : at
            ? `Every day at ${at}`
            : `On the schedule ${schedule.schedule}`}
      </Heading>
      {wrong ? <Said tone="bad">{wrong}</Said> : null}
      <p className="m-0 text-[13px] text-text-2">
        {schedule.state === 'off'
          ? 'Have phlo make one every day, and you only lose a day when something goes wrong.'
          : `${kept(found)} The computer has to be on at that time.`}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" onClick={() => onAsk({ what: 'plan' })}>
          {schedule.state === 'off' ? 'Back up every day' : 'Change this'}
        </Button>
        {schedule.state === 'off' ? null : (
          <Button variant="ghost" onClick={() => onAsk({ what: 'unplan' })}>
            Stop it
          </Button>
        )}
      </div>
    </Panel>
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
    <Panel className="flex flex-col items-start gap-2.5 p-5">
      <Heading level={2}>
        {remote ? `A copy goes to ${remote.bucket}` : 'Only on this computer'}
      </Heading>
      <p className="m-0 text-[13px] text-text-2">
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
    </Panel>
  )
}
