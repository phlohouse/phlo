/** Shows every version of a table with the run that made it, and goes back to one. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { rollbackAssetSnapshot } from '@/lib/data/api/assets'
import { happenings } from '@/lib/table-facts'
import { moment, useTimeZone } from '@/lib/time'
import { cn } from '@/lib/utils'
import { number } from '@/lib/words'
import { ActionButton } from '@/components/phlo/action-button'
import { EmptyState } from '@/components/phlo/states'
import { Dot, Mono } from '@/components/phlo/status'
import { Badge } from '@/components/ui/badge'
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
import { Said } from '@/components/ui/notice'
import { ProblemsItHad } from '@/components/problems/history'
import type { Happening } from '@/lib/table-facts'
import type { AssetSnapshots } from '@/lib/data/api/assets'
import type { TableAbout } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

type Version = AssetSnapshots['items'][number]

const columns =
  '@two/page:grid @two/page:grid-cols-[10px_130px_minmax(0,1fr)_110px_120px_130px] @two/page:items-center @two/page:gap-4'

function Row({
  item,
  current,
  env,
  zone,
  now,
  onGoBack,
}: {
  item: Happening
  current: boolean
  env: Env
  zone: string
  now: string
  onGoBack: ((version: Version) => void) | null
}) {
  const { version } = item
  return (
    <li
      className={cn(
        'flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-line-soft py-2.5 text-[13px] last:border-0 @two/page:min-h-11 @two/page:py-1.5',
        columns,
      )}
    >
      <Dot tone={item.failed ? 'bad' : current ? 'ok' : 'neutral'} />
      <time dateTime={item.at} className="tabular-nums" title={item.at}>
        {moment(item.at, zone, now)}
      </time>
      <span
        className={cn(
          'w-full min-w-0 [overflow-wrap:anywhere] @two/page:w-auto',
          item.failed && 'text-bad-text',
        )}
      >
        {item.words}
        {item.partition ? (
          <span className="text-muted-foreground"> for {item.partition}</span>
        ) : null}
      </span>
      <span className="text-muted-foreground tabular-nums @two/page:text-right">
        {item.rows === null ? '' : `${number(item.rows)} rows`}
      </span>
      <span>
        {item.run ? (
          <Link to="/runs/$runId" params={{ runId: item.run }} search={{ env }}>
            See the run
          </Link>
        ) : null}
      </span>
      <span className="@two/page:text-right">
        {current ? (
          <Badge variant="ok">In use now</Badge>
        ) : version && onGoBack ? (
          <Button variant="link" onClick={() => onGoBack(version)}>
            Go back to this
          </Button>
        ) : null}
      </span>
    </li>
  )
}

export function HistoryTab({
  about,
  versions,
  kept,
  env,
  onChanged,
}: {
  about: TableAbout
  /** The folder that has every version of an exported file. */
  kept?: string | null
  versions: AssetSnapshots | null
  env: Env
  onChanged: () => void
}) {
  const zone = useTimeZone()
  const [chosen, setChosen] = React.useState<Version | null>(null)
  const all = happenings(about, versions)
  const file = about.table.kind === 'file'
  const canGoBack = Boolean(
    versions?.metadata_location &&
    versions.table_name &&
    versions.current_snapshot_id,
  )
  const problems = <ProblemsItHad env={env} table={about.table.asset_id} />
  if (!all.length)
    return (
      <div className="flex flex-col gap-4 px-3 py-3 @two/page:p-4">
        {problems}
        <EmptyState title="Nothing has happened to it yet">
          {file
            ? 'Each time it is written shows up here.'
            : 'Each load shows up here, and you can go back to the table as it was then.'}
        </EmptyState>
      </div>
    )
  return (
    <div className="flex flex-col gap-4 px-3 py-3 @two/page:p-4">
      {problems}
      <p className="m-0 text-[13px] text-text-2">
        {file
          ? `Each time it was written in the last 7 days.${kept ? ` Every version of it is kept in ${kept}.` : ''}`
          : versions
            ? 'Each load leaves a version of the table. Going back to one changes what everyone sees, and the later versions are kept.'
            : 'This table’s store doesn’t keep earlier versions that phlo can read, so this shows its runs of the last 7 days.'}
      </p>
      <ul aria-label="What happened to it" className="m-0 list-none p-0">
        {all.map((item) => (
          <Row
            key={item.id}
            item={item}
            current={
              item.version?.snapshot_id === versions?.current_snapshot_id &&
              item.version !== null
            }
            env={env}
            zone={zone}
            now={about.observed_at}
            onGoBack={canGoBack ? setChosen : null}
          />
        ))}
      </ul>
      {versions && chosen ? (
        <GoBack
          key={chosen.snapshot_id}
          versions={versions}
          chosen={chosen}
          when={moment(
            new Date(chosen.timestamp_ms).toISOString(),
            zone,
            about.observed_at,
          )}
          onClose={(changed) => {
            setChosen(null)
            if (changed) onChanged()
          }}
        />
      ) : null}
    </div>
  )
}

type Progress =
  { kind: 'idle' | 'pending' | 'done' } | { kind: 'failed'; message: string }

function useGoBack(versions: AssetSnapshots, chosen: Version) {
  const [state, setState] = React.useState<Progress>({ kind: 'idle' })
  const submitting = React.useRef(false)
  const key = React.useRef<string | null>(null)
  async function goBack() {
    const { env, nessie_ref: ref, table_name: table } = versions
    const revision = versions.metadata_location
    if (!table || !revision || submitting.current || state.kind === 'done')
      return
    submitting.current = true
    setState({ kind: 'pending' })
    try {
      const kept = `phlo:rollback:${env}:${ref}:${table}:${revision}:${chosen.snapshot_id}`
      key.current ??= sessionStorage.getItem(kept) ?? crypto.randomUUID()
      sessionStorage.setItem(kept, key.current)
      await rollbackAssetSnapshot({
        data: {
          env,
          table_name: table,
          snapshot_id: chosen.snapshot_id,
          expected_metadata_location: revision,
          nessie_ref: ref,
          idempotency_key: key.current,
          confirmed: true,
        },
      })
      setState({ kind: 'done' })
    } catch (caught) {
      setState({
        kind: 'failed',
        message: caught instanceof Error ? caught.message : 'It did not work.',
      })
    } finally {
      submitting.current = false
    }
  }
  return { state, goBack }
}

export function GoBack({
  versions,
  chosen,
  when,
  onClose,
}: {
  versions: AssetSnapshots
  chosen: Version
  when: string
  onClose: (changed: boolean) => void
}) {
  const [sure, setSure] = React.useState(false)
  const { state, goBack } = useGoBack(versions, chosen)
  const done = state.kind === 'done'
  const pending = state.kind === 'pending'
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !pending) onClose(done)
      }}
    >
      <DialogContent>
        <form
          className="flex min-h-0 flex-col"
          onSubmit={(event) => {
            event.preventDefault()
            if (sure) void goBack()
          }}
        >
          <DialogHeader>
            <DialogTitle>Go back to the version of {when}</DialogTitle>
            <DialogDescription>
              <Mono>{versions.table_name}</Mono> in {versions.env}
            </DialogDescription>
          </DialogHeader>
          <DialogBody>
            <p className="m-0 text-[13px] leading-normal">
              Everyone sees the table as it was then. The later versions are
              kept, so you can come back. The next load adds to the version you
              choose.
            </p>
            <p className="m-0 text-[12.5px] text-muted-foreground">
              You need to be allowed to change tables. If people sign in here,
              phlo may ask you to sign in again first.
            </p>
            <CheckLine
              checked={sure}
              onCheckedChange={setSure}
              disabled={pending || done}
            >
              Yes, go back in {versions.env}
            </CheckLine>
            {state.kind === 'failed' ? (
              <Said tone="bad">{state.message}</Said>
            ) : null}
            {done ? (
              <Said tone="info">Done. The table is as it was at {when}.</Said>
            ) : null}
          </DialogBody>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={pending}
              onClick={() => onClose(done)}
            >
              {done ? 'Close' : 'Cancel'}
            </Button>
            {done ? null : (
              <ActionButton
                type="submit"
                variant="destructive"
                disabled={!sure || pending}
              >
                {pending ? 'Going back…' : 'Go back'}
              </ActionButton>
            )}
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
