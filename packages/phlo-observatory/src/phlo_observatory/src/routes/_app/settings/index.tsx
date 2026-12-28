/** Everything someone can choose about the lakehouse, in one list, with what a change restarts. */
import * as React from 'react'
import {
  Link,
  createFileRoute,
  getRouteApi,
  useBlocker,
  useRouter,
} from '@tanstack/react-router'
import { z } from 'zod'
import { SetupDialog, setupSteps } from '@/components/ask/setup'
import { AssistantNow, KeyRow, useModelNames } from '@/components/ask/settings'
import { AlertsSetting } from '@/components/host/alerts'
import { AdminsOnly } from '@/components/host/admins-only'
import { ListTop } from '@/components/host/list-top'
import { NotSeen } from '@/components/host/not-seen'
import { ExtensionSettingsPanels } from '@/components/phlo/extension-slots'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Connections, NotReady } from '@/components/settings/readiness'
import { SaveDialog } from '@/components/settings/save-dialog'
import { SettingRow } from '@/components/settings/setting-row'
import { Button } from '@/components/ui/button'
import { SearchInput } from '@/components/ui/input'
import { Listed } from '@/components/ui/listed'
import { Notice } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { SideList } from '@/components/ui/side'
import { ListPad, ListStrip } from '@/components/ui/split'
import { optionalRead } from '@/lib/data/api/client'
import { getAlerts, getHostJobs } from '@/lib/data/api/host'
import { getProjectSettings, groups } from '@/lib/data/api/project-settings'
import { getReadiness } from '@/lib/data/api/readiness'
import {
  getSettings,
  saveSettings,
  settingsSchema,
} from '@/lib/data/api/settings'
import {
  applies,
  choose,
  countUnsaved,
  forFile,
  groupTitles,
  isChosen,
  isOutOfReach,
  matches,
  rowsOf,
  unsaved,
  valueOf,
  withDraft,
} from '@/lib/settings-list'
import { useRead } from '@/lib/use-read'
import { useRefresh } from '@/lib/use-refresh'
import { errorWords } from '@/lib/words'
import type { Draft, Extension, Row } from '@/lib/settings-list'
import type { InstalledExtension } from '@/lib/data/api/extensions'

const views = ['all', 'chosen', ...groups, 'connections'] as const
type View = (typeof views)[number]

/** The frame around every page has already read who is here and what is installed. */
const appRoute = getRouteApi('/_app')

export const Route = createFileRoute('/_app/settings/')({
  validateSearch: z.object({
    /** The part of the list that shows. */
    show: z.enum(views).optional().catch(undefined),
    /** The step of setting up Ask phlo that is open. */
    setup: z.enum(setupSteps).optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps: { env } }) => {
    const [app, look, host, readiness] = await Promise.all([
      optionalRead(getSettings()),
      getProjectSettings({ data: { env } }),
      getHostJobs({ data: { env } }).catch(() => null),
      optionalRead(getReadiness({ data: env })),
    ])
    return { app, look, host, readiness }
  },
  head: () => ({ meta: [{ title: 'Settings · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: SettingsPage,
})

const hasPage = ({ manifest }: InstalledExtension) =>
  (manifest.ui?.routes ?? []).some((route) => Boolean(route.module))

const withTitle = ({ name, manifest }: InstalledExtension): Extension => ({
  name,
  title: manifest.ui?.nav?.[0]?.title ?? name,
})

/** Asks before someone leaves, by the menu or by the browser, while something is not saved. */
function useLeaveGuard(active: boolean) {
  useBlocker({
    shouldBlockFn: ({ current, next }) =>
      active &&
      next.routeId !== current.routeId &&
      !window.confirm('Leave Settings without saving your changes?'),
    enableBeforeUnload: () => active,
  })
}

function SettingsPage() {
  const { app } = Route.useLoaderData()
  return app.state === 'available' && !app.data ? (
    <AdminsOnly page="Settings" title="Only admins see the settings">
      Ask one of them if something should work differently.
    </AdminsOnly>
  ) : (
    <AllSettings />
  )
}

function AllSettings() {
  const { look } = Route.useLoaderData()
  const { env, setup } = Route.useSearch()
  const router = useRouter()
  const [draft, setDraft] = React.useState<Draft>({})
  const [words, setWords] = React.useState('')
  const [asking, setAsking] = React.useState(false)
  const { rows, pages, onSaved } = useRows()
  const waiting = unsaved(rows, draft)
  const save = useSave({ rows, draft, setDraft, pages, onSaved })
  const show = Route.useSearch().show ?? 'all'
  useLeaveGuard(waiting.length > 0)
  useRefresh(look?.looking ? 2 : 30, !asking && !save.busy)

  const chosen = rows.filter((row) => isChosen(row, draft)).length
  return (
    <>
      <PageHeader
        title="Settings"
        meta={chosen ? `${chosen} changed from the default` : undefined}
        actions={
          <SearchInput
            aria-label="Find a setting"
            placeholder="Find a setting"
            className="w-56"
            value={words}
            onChange={(event) => setWords(event.target.value)}
          />
        }
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto @two/page:flex-row @two/page:overflow-hidden">
        <Sections show={show} rows={rows} draft={draft} />
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          {save.said}
          <div className="flex min-h-0 flex-1 flex-col @two/page:overflow-y-auto">
            <Top busy={asking} />
            {show === 'connections' ? (
              <Where />
            ) : (
              <Choices
                show={show}
                words={words.trim()}
                rows={rows}
                draft={draft}
                wrong={save.wrong}
                onDraft={(next) => {
                  save.forget()
                  setDraft(next)
                }}
              />
            )}
          </div>
          <SaveBar
            count={waiting.length}
            busy={save.busy}
            onDiscard={() => setDraft({})}
            onSave={() => save.start(() => setAsking(true))}
          />
        </div>
      </div>
      {setup ? (
        <SetupDialog
          key={setup}
          env={env}
          step={setup}
          onClose={() =>
            void router.navigate({
              to: '/settings',
              search: { env, show: 'assistant' },
              replace: true,
            })
          }
        />
      ) : null}
      {asking ? (
        <SaveDialog
          env={env}
          rows={rows}
          draft={draft}
          helperRuns={look?.helper.running ?? false}
          onClose={() => {
            setAsking(false)
            void router.invalidate()
          }}
          onDone={(job) => {
            if (job.state === 'done') void save.app(job.finished_at)
          }}
        />
      ) : null}
    </>
  )
}

/** What went wrong, and what the lakehouse's computer is doing. */
function Top({ busy }: { busy: boolean }) {
  const { app, look, host } = Route.useLoaderData()
  return (
    <>
      {look ? <ListTop look={look} host={host} busy={busy} /> : null}
      {app.state === 'unavailable' ? (
        <Notice tone="bad" strip>
          {app.error}
        </Notice>
      ) : null}
      {look && !look.result ? (
        <ListPad>
          <NotSeen what="the settings in phlo.yaml" look={look} />
        </ListPad>
      ) : null}
    </>
  )
}

function Where() {
  const shell = appRoute.useLoaderData()
  const { readiness } = Route.useLoaderData()
  return (
    <Connections
      env={shell.env}
      binding={shell.environmentBinding}
      readiness={readiness}
    />
  )
}

function Choices({
  show,
  words,
  ...list
}: {
  show: View
  words: string
  rows: Array<Row>
  draft: Draft
  wrong: Wrong
  onDraft: (draft: Draft) => void
}) {
  const shell = appRoute.useLoaderData()
  const { look, readiness } = Route.useLoaderData()
  const { rows, draft } = list
  // Until the computer answers, only the settings of these pages are there.
  const waits = !look?.result && !words
  const isIn = (row: Row) =>
    show === 'all' ||
    row.group === show ||
    (show === 'chosen' && isChosen(row, draft))
  return (
    <>
      {show === 'all' && !words ? <NotReady readiness={readiness} /> : null}
      {show === 'assistant' && look?.result ? (
        <AssistantNow env={shell.env} />
      ) : null}
      <Groups
        {...list}
        env={shell.env}
        waits={waits}
        shown={rows.filter(
          (row) =>
            isIn(row) && matches(row, words) && applies(rows, row, draft),
        )}
      />
      {show === 'pages' ? (
        <ExtensionSettingsPanels
          env={shell.env}
          extensions={shell.extensions.filter(
            (one) =>
              hasPage(one) &&
              rows.some(
                (row) => row.id === `extensions.${one.name}` && row.value,
              ),
          )}
        />
      ) : null}
    </>
  )
}

function SaveBar({
  count,
  busy,
  onDiscard,
  onSave,
}: {
  count: number
  busy: boolean
  onDiscard: () => void
  onSave: () => void
}) {
  return count ? (
    <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-line bg-sunken px-3 py-2 text-[13px] @max-two/page:sticky @max-two/page:bottom-0">
      <span className="mr-auto font-medium" role="status">
        {countUnsaved(count)}
      </span>
      <Button variant="outline" disabled={busy} onClick={onDiscard}>
        Discard
      </Button>
      <Button disabled={busy} onClick={onSave}>
        {busy ? 'Saving' : 'Save'}
      </Button>
    </div>
  ) : null
}

/** The list, with what was just saved until the lakehouse's computer read the file again. */
function useRows() {
  const shell = appRoute.useLoaderData()
  const { app, look } = Route.useLoaderData()
  const [saved, setSaved] = React.useState<{
    values: Draft
    at: string
  } | null>(null)
  const pages = shell.extensions.filter(hasPage).map(withTitle)
  const rows = rowsOf(
    look?.result?.settings ?? [],
    app.state === 'available' ? (app.data?.settings ?? null) : null,
    pages,
    {
      branches: look?.result?.branches,
      upkeep: look?.result?.looks_after_tables,
    },
  )
  // An answer from before the save still has the old values, also when it came in later.
  const old = saved && Date.parse(look?.seen_at ?? '') <= Date.parse(saved.at)
  const values = old ? saved.values : {}
  return {
    rows: rows.map((row) => ({ ...row, value: valueOf(row, values) })),
    pages,
    onSaved: (now: Draft, at: string) => setSaved({ values: now, at }),
  }
}

/** What is wrong with a setting that someone filled in, by the id of its row. */
type Wrong = Partial<Record<string, string>>

const valuesOf = (rows: Array<Row>, draft: Draft): Draft =>
  Object.fromEntries(rows.map((row) => [row.id, valueOf(row, draft)]))

/** Keeps what this app holds itself, and offers the way back. */
function useSave({
  rows,
  draft,
  setDraft,
  pages,
  onSaved,
}: {
  rows: Array<Row>
  draft: Draft
  setDraft: (draft: Draft) => void
  pages: Array<Extension>
  onSaved: (values: Draft, at: string) => void
}) {
  const router = useRouter()
  const { app: loaded } = Route.useLoaderData()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [wrong, setWrong] = React.useState<Wrong>({})
  const [before, setBefore] = React.useState<Draft | null>(null)

  /** What this app would keep, or why it cannot. */
  const next = () => {
    if (loaded.state !== 'available') throw new Error(loaded.error)
    if (!loaded.data) throw new Error('Only admins change the settings.')
    const settings = settingsSchema.safeParse(
      withDraft(loaded.data.settings, pages, draft),
    )
    if (settings.success) return settings.data
    const found = Object.fromEntries(
      settings.error.issues.map(({ path, message }) => [
        path.join('.'),
        message,
      ]),
    )
    setWrong(found)
    throw new Error(
      Object.entries(found)
        .map(([id, message]) => {
          const row = rows.find((one) => one.id === id)
          return row ? `${row.title}: ${message}` : message
        })
        .join(' '),
    )
  }
  const waiting = unsaved(rows, draft)
  const own = waiting.filter((row) => row.kept === 'app')
  /** Comes last: what is in phlo.yaml is saved by now, whatever happens here. */
  const app = async (fileSavedAt?: string | null) => {
    const file = waiting.filter((row) => row.kept === 'file')
    setBefore(valuesOf(file, {}))
    if (fileSavedAt) onSaved(valuesOf(file, draft), fileSavedAt)
    setDraft(valuesOf(own, draft))
    setBusy(true)
    try {
      if (own.length && loaded.state === 'available' && loaded.data)
        await saveSettings({
          data: {
            expectedVersion: loaded.data.version,
            settings: next(),
            idempotencyKey: crypto.randomUUID(),
          },
        })
      await router.invalidate()
      setBefore(valuesOf(waiting, {}))
      setDraft({})
    } catch (reason) {
      setError(errorWords(reason))
      // Someone else may have saved first. What is filled in here stays.
      await router.invalidate()
    } finally {
      setBusy(false)
    }
  }
  /** What was wrong may not be any more. */
  const forget = () => {
    setError(null)
    setWrong({})
  }
  /** Asks first when phlo.yaml changes, once the rest can be saved too. */
  const start = (ask: () => void) => {
    forget()
    try {
      if (own.length) next()
      if (forFile(rows, draft).length) ask()
      else void app()
    } catch (reason) {
      setError(errorWords(reason))
    }
  }
  const canGoBack = !rows.some(
    (row) => before && row.id in before && isOutOfReach(row),
  )
  const said = error ? (
    <Notice tone="bad" strip>
      {error}
    </Notice>
  ) : before && !Object.keys(draft).length ? (
    <Notice tone="ok" strip className="flex items-center gap-3">
      Saved.
      {canGoBack ? (
        <Button
          variant="link"
          onClick={() => {
            setDraft(before)
            setBefore(null)
          }}
        >
          Go back to how it was
        </Button>
      ) : null}
    </Notice>
  ) : null
  return { app, busy, said, start, wrong, forget }
}

function Groups({
  env,
  waits,
  rows,
  shown,
  draft,
  wrong,
  onDraft,
}: {
  env: string
  waits: boolean
  rows: Array<Row>
  shown: Array<Row>
  draft: Draft
  wrong: Wrong
  onDraft: (draft: Draft) => void
}) {
  const provider = rows.find((row) => row.id === 'assistant.provider')
  const chatter = rows.find((row) => row.id === 'assistant.chat_provider')
  const shows = (id: string) => shown.some((row) => row.id === id)
  // What a provider has is known once it is saved who that is.
  const saved = (...ids: Array<string>) => !ids.some((id) => id in draft)
  const models = useModelNames(
    env,
    false,
    shows('assistant.model'),
    saved('assistant.provider', 'assistant.address'),
  )
  const chatModels = useModelNames(
    env,
    true,
    shows('assistant.chat_model'),
    saved('assistant.chat_provider'),
  )
  const names: Partial<Record<string, Array<string>>> = {
    'assistant.model': models,
    'assistant.chat_model': chatModels,
  }
  const talks = chatter ? valueOf(chatter, draft) : ''
  const chatHasKey = talks && provider && talks !== valueOf(provider, draft)
  if (!shown.length && rows.length)
    return waits ? null : (
      <ListPad>
        <EmptyState title="No setting like that">
          Look for another word, or in another part of the list.
        </EmptyState>
      </ListPad>
    )
  return groups
    .map((group) => ({
      group,
      members: shown.filter((row) => row.group === group),
    }))
    .filter(({ members }) => members.length)
    .map(({ group, members }) => (
      <section key={group} aria-label={groupTitles[group]} className="shrink-0">
        <ListStrip title={groupTitles[group]} />
        {group === 'alerts' ? <WhereAlertsGo env={env} /> : null}
        <ul className="m-0 list-none p-0">
          {members.map((row) => (
            <React.Fragment key={row.id}>
              <SettingRow
                rows={rows}
                row={row}
                draft={draft}
                suggestions={names[row.id]}
                wrong={wrong[row.id]}
                onChoose={(value) => onDraft(choose(rows, draft, row, value))}
              />
              {row === provider ? <KeyRow env={env} /> : null}
              {row === chatter && chatHasKey ? <KeyRow env={env} chat /> : null}
            </React.Fragment>
          ))}
        </ul>
      </section>
    ))
}

/** Where phlo tells people that something went wrong. */
function WhereAlertsGo({ env }: { env: string }) {
  const { host } = Route.useLoaderData()
  const { value, error, pending } = useRead(['home-alerts', env], () =>
    getAlerts({ data: { env } }),
  )
  return pending ? null : (
    <ListPad className="flex flex-col gap-2 border-b border-line-soft text-[13px]">
      {error ? (
        <Notice tone="bad">{error}</Notice>
      ) : (
        <AlertsSetting
          env={env}
          alerts={value}
          helperRuns={host?.helper.running ?? false}
        />
      )}
    </ListPad>
  )
}

const elsewhere = [
  { label: 'Backups', to: '/backups' },
  { label: 'People and access', to: '/people' },
  { label: 'Passwords and keys', to: '/passwords' },
  { label: 'Jobs and schedules', to: '/pipelines' },
  { label: 'What agents may do', to: '/requests', show: 'permissions' },
] as const

function Sections({
  show,
  rows,
  draft,
}: {
  show: View
  rows: Array<Row>
  draft: Draft
}) {
  const parts: Array<{ view: View; label: string; count?: number }> = [
    { view: 'all', label: 'Everything' },
    {
      view: 'chosen',
      label: 'Changed from the default',
      count: rows.filter((row) => isChosen(row, draft)).length,
    },
    ...groups
      .filter((group) => rows.some((row) => row.group === group))
      .map((group) => ({ view: group, label: groupTitles[group] })),
    { view: 'connections', label: 'Connections' },
  ]
  const navigate = Route.useNavigate()
  const open = (view: View) =>
    void navigate({
      search: (before) => ({
        ...before,
        show: view === 'all' ? undefined : view,
      }),
    })
  return (
    <>
      <ListPad className="border-b border-line @two/page:hidden">
        <Select
          aria-label="Part of the settings"
          value={show}
          options={parts.map(({ view, label }) => ({ value: view, label }))}
          onValueChange={open}
        />
      </ListPad>
      <SideList
        name="settings"
        hides
        aria-label="Parts of the settings"
        className="space-y-3"
      >
        <Listed title="Settings">
          {parts.map(({ view, label, count }) => (
            <li key={view}>
              <Button
                variant="item"
                aria-current={show === view ? 'true' : undefined}
                className="min-h-7 px-2 py-0"
                onClick={() => open(view)}
              >
                <span className="min-w-0 flex-1 truncate">{label}</span>
                {count ? (
                  <span className="text-[11.5px] text-muted-foreground">
                    {count}
                  </span>
                ) : null}
              </Button>
            </li>
          ))}
        </Listed>
        <Listed title="On a page of their own">
          {elsewhere.map(({ label, to, ...more }) => (
            <li key={to}>
              <Button
                variant="item"
                className="min-h-7 px-2 py-0"
                nativeButton={false}
                render={
                  <Link to={to} search={({ env }) => ({ env, ...more })} />
                }
              >
                {label}
              </Button>
            </li>
          ))}
        </Listed>
      </SideList>
    </>
  )
}
