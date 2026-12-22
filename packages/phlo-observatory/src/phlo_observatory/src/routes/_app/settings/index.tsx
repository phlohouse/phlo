/** Defines the tabbed Settings workspace for features, extensions, policies, and health. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import {
  ActivityIcon,
  BarChart3Icon,
  BoxIcon,
  CheckCircle2Icon,
  DatabaseIcon,
  Loader2Icon,
  NotebookIcon,
  PuzzleIcon,
  ShieldCheckIcon,
  SlidersHorizontalIcon,
  SparklesIcon,
  SquareTerminalIcon,
} from 'lucide-react'
import {
  PhloApiError,
  environmentServices,
  optionalRead,
  serviceHealthLabel,
  serviceHealthTone,
} from '@/lib/data/api/client'
import { getShell } from '@/lib/data/api/core'
import {
  emptySettings,
  getSettings,
  saveSettings,
  settingsSchema,
} from '@/lib/data/api/settings'
import { PageHeader } from '@/components/phlo/page'
import { ExtensionSettingsPanels } from '@/components/phlo/extension-slots'
import { Dot, LayerSwatch, Mono } from '@/components/phlo/status'
import { SettingsFrame } from '@/components/settings/frame'
import { Button } from '@/components/ui/button'
import { CardDescription, CardTitle } from '@/components/ui/card'
import { Field, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import { PanelUnavailable } from '@/components/phlo/states'
import { getReadiness } from '@/lib/data/api/readiness'
import { QueryPreviewStatus } from '@/components/query/preview-status'
import type { Settings, WorkspaceFeatures } from '@/lib/data/api/settings'
import type { InstalledExtension } from '@/lib/data/api/extensions'
import type { ObservatoryServiceList } from '@/lib/data/api/client'

export const Route = createFileRoute('/_app/settings/')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps }) => {
    const [health, configuration, readiness] = await Promise.all([
      getShell({ data: deps.env }),
      getSettings()
        .then((value) => ({ value, error: null }))
        .catch((error: unknown) => {
          if (
            error instanceof PhloApiError &&
            [401, 403].includes(error.status)
          )
            throw error
          return {
            value: null,
            error:
              error instanceof Error
                ? error.message
                : 'Settings could not be loaded.',
          }
        }),
      optionalRead(getReadiness({ data: deps.env })),
    ])
    return { ...health, configuration, readiness }
  },
  head: () => ({ meta: [{ title: 'Settings · phlo' }] }),
  component: SettingsPage,
})

type SettingsTab = 'features' | 'policies' | 'health'

const connectionNames: Record<string, string> = {
  nessie: 'Nessie catalog',
  dagster: 'Dagster',
  postgres: 'Postgres',
  minio: 'Object store',
  trino: 'Trino',
  'phlo-api': 'Phlo API',
}

const featureDefinitions: Array<{
  key: keyof WorkspaceFeatures
  title: string
  description: string
  hint?: string
  Icon: React.ComponentType<{ className?: string; strokeWidth?: number }>
}> = [
  {
    key: 'notebooks',
    title: 'Notebooks',
    description:
      'Interactive SQL and Python notebook workspace backed by lakehouse tables.',
    hint: 'Running cells needs the kernels: phlo services add notebooks.',
    Icon: NotebookIcon,
  },
  {
    key: 'query',
    title: 'Query workbench',
    description:
      'Ad-hoc Trino SQL editor, schema browser, EXPLAIN plans, and saved queries.',
    Icon: SquareTerminalIcon,
  },
  {
    key: 'transform',
    title: 'Transform workspace',
    description:
      'Draft, compile, preview, and execute SQL transformation models.',
    Icon: SparklesIcon,
  },
  {
    key: 'dataProducts',
    title: 'Data products',
    description:
      'Curated collections of governed datasets with owners and consumers.',
    Icon: BoxIcon,
  },
  {
    key: 'metrics',
    title: 'Metrics',
    description:
      'Semantic business metric definitions layered over observed lakehouse assets.',
    Icon: BarChart3Icon,
  },
]

function saveStatus(
  pending: boolean,
  dirty: boolean,
  saved: boolean,
  loaded: Settings | undefined,
  version: number,
) {
  if (pending) return 'Saving…'
  if (dirty) return 'Unsaved changes'
  if (saved) return 'Saved'
  return loaded ? `Version ${version}` : 'Unavailable'
}

function ToggleSwitch({
  checked,
  onCheckedChange,
  disabled,
  label,
}: {
  checked: boolean
  onCheckedChange: (checked: boolean) => void
  disabled?: boolean
  label: string
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onCheckedChange(!checked)}
      className={cn(
        'relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full border transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50',
        checked
          ? 'border-foreground bg-foreground'
          : 'border-border-strong bg-soft',
      )}
    >
      <span
        aria-hidden
        className={cn(
          'pointer-events-none block size-4 rounded-full shadow-xs transition-transform',
          checked
            ? 'translate-x-[22px] bg-background'
            : 'translate-x-[3px] bg-muted-foreground/70',
        )}
      />
    </button>
  )
}

function ToggleRow({
  title,
  description,
  checked,
  onCheckedChange,
  disabled,
  badge,
  icon,
}: {
  title: React.ReactNode
  description?: React.ReactNode
  checked: boolean
  onCheckedChange: (checked: boolean) => void
  disabled?: boolean
  badge?: React.ReactNode
  icon?: React.ReactNode
}) {
  return (
    <div className="flex items-start justify-between gap-4 border-t border-line-soft py-3 first:border-t-0 first:pt-0 last:pb-0">
      <div className="flex min-w-0 items-start gap-3">
        {icon ? (
          <div className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg border border-border bg-soft text-text-2">
            {icon}
          </div>
        ) : null}
        <div className="flex min-w-0 flex-col gap-0.5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium text-foreground">{title}</span>
            {badge}
          </div>
          {description ? (
            <p className="m-0 text-[13px] leading-relaxed text-muted-foreground">
              {description}
            </p>
          ) : null}
        </div>
      </div>
      <div className="pt-0.5">
        <ToggleSwitch
          checked={checked}
          onCheckedChange={onCheckedChange}
          disabled={disabled}
          label={typeof title === 'string' ? title : 'Toggle setting'}
        />
      </div>
    </div>
  )
}

function StatusPill({
  tone,
  children,
}: {
  tone: 'ok' | 'neutral' | 'warn' | 'bad'
  children: React.ReactNode
}) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11.5px] font-medium',
        tone === 'ok' && 'border-ok/30 bg-ok/10 text-ok-text',
        tone === 'warn' && 'border-warn/40 bg-warn-soft text-warn-text',
        tone === 'bad' && 'border-bad/40 bg-bad/10 text-bad-text',
        tone === 'neutral' && 'border-border bg-soft text-muted-foreground',
      )}
    >
      <Dot tone={tone} />
      {children}
    </span>
  )
}

function SettingsHeaderActions({
  pending,
  dirty,
  saved,
  loaded,
  version,
  onDiscard,
  onSave,
}: {
  pending: boolean
  dirty: boolean
  saved: boolean
  loaded: Settings | undefined
  version: number
  onDiscard: () => void
  onSave: () => void
}) {
  const statusTone = dirty
    ? 'font-medium text-warn-text'
    : saved
      ? 'text-ok-text'
      : 'text-muted-foreground'
  return (
    <>
      <span
        className={cn(
          'hidden items-center gap-1.5 text-[13px] sm:inline-flex',
          statusTone,
        )}
        aria-live="polite"
      >
        {saved && !dirty ? <CheckCircle2Icon className="size-3.5" /> : null}
        {saveStatus(pending, dirty, saved, loaded, version)}
      </span>
      <Button
        variant="outline"
        className="h-10 lg:h-8"
        disabled={!dirty || pending}
        onClick={onDiscard}
      >
        Discard
      </Button>
      <Button
        className="h-10 lg:h-8"
        disabled={!dirty || pending || !loaded}
        onClick={onSave}
      >
        {pending ? <Loader2Icon className="animate-spin" /> : null} Save changes
      </Button>
    </>
  )
}

function SettingsTabBar({
  tabs,
  tab,
  dirty,
  onSelect,
}: {
  tabs: Array<{
    id: SettingsTab
    label: string
    meta: string
    Icon: React.ComponentType<{ className?: string; strokeWidth?: number }>
  }>
  tab: SettingsTab
  dirty: boolean
  onSelect: (id: SettingsTab) => void
}) {
  return (
    <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-line bg-card/60 px-4 py-2.5 lg:px-6">
      <div
        role="tablist"
        aria-label="Lakehouse settings categories"
        className="flex flex-wrap gap-1.5"
      >
        {tabs.map(({ id, label, meta, Icon }) => {
          const active = tab === id
          return (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => onSelect(id)}
              className={cn(
                'flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-1.5 text-[13px] transition-colors',
                active
                  ? 'border-foreground bg-foreground text-background'
                  : 'border-border bg-card text-text-2 hover:bg-soft hover:text-foreground',
              )}
            >
              <Icon className="size-3.5 shrink-0" strokeWidth={1.8} />
              <span className="font-medium">{label}</span>
              <span
                className={cn(
                  'hidden text-[11.5px] 2xl:inline',
                  active ? 'opacity-80' : 'text-muted-foreground',
                )}
              >
                {meta}
              </span>
            </button>
          )
        })}
      </div>
      {dirty ? (
        <span className="text-xs font-medium text-warn-text">
          Changes apply workspace-wide after saving
        </span>
      ) : null}
    </div>
  )
}

function splitExtensions(extensions: Array<InstalledExtension>) {
  const hasUi = (ext: InstalledExtension) =>
    (ext.manifest.ui?.routes ?? []).some((route) => Boolean(route.module))
  return {
    uiExtensions: extensions.filter(hasUi),
    backendExtensions: extensions.filter((ext) => !hasUi(ext)),
  }
}

function useUnsavedChangesGuard(dirty: boolean) {
  React.useEffect(() => {
    if (!dirty || typeof window === 'undefined') return
    const handleBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', handleBeforeUnload)
    return () => window.removeEventListener('beforeunload', handleBeforeUnload)
  }, [dirty])
}

function SettingsPage() {
  const router = useRouter()
  const {
    env,
    services,
    environmentBinding,
    configuration,
    readiness,
    extensions,
  } = Route.useLoaderData()
  const loaded = configuration.value
  const [tab, setTab] = React.useState<SettingsTab>('features')
  const [s, setS] = React.useState<Settings>(loaded?.settings ?? emptySettings)
  const [savedS, setSavedS] = React.useState<Settings>(
    loaded?.settings ?? emptySettings,
  )
  const [version, setVersion] = React.useState(loaded?.version ?? 0)
  const [pending, setPending] = React.useState(false)
  const [error, setError] = React.useState<string | null>(configuration.error)
  const [saved, setSaved] = React.useState(false)
  const dirty = JSON.stringify(s) !== JSON.stringify(savedS)
  const set = <TKey extends keyof Settings>(
    key: TKey,
    value: Settings[TKey],
  ) => {
    setSaved(false)
    setS((previous) => ({ ...previous, [key]: value }))
  }

  const toggleFeature = (key: keyof WorkspaceFeatures, enabled: boolean) => {
    set('features', { ...s.features, [key]: enabled })
  }

  const toggleExtension = (name: string, enabled: boolean) => {
    const next = enabled
      ? s.disabledExtensions.filter((item) => item !== name)
      : Array.from(new Set([...s.disabledExtensions, name]))
    set('disabledExtensions', next)
  }

  useUnsavedChangesGuard(dirty)

  React.useEffect(() => {
    if (!loaded || loaded.version <= version) return
    if (dirty) {
      setError(
        `Saved settings changed to version ${loaded.version} while you were editing. Discard or reload before saving.`,
      )
      return
    }
    setS(loaded.settings)
    setSavedS(loaded.settings)
    setVersion(loaded.version)
    setError(null)
  }, [loaded?.version])

  const save = async () => {
    const validated = settingsSchema.safeParse(s)
    if (!validated.success) {
      setError(validated.error.issues.map((issue) => issue.message).join(' '))
      return
    }
    setPending(true)
    setError(null)
    try {
      const result = await saveSettings({
        data: {
          expectedVersion: version,
          settings: s,
          idempotencyKey: crypto.randomUUID(),
        },
      })
      setS(result.settings)
      setSavedS(result.settings)
      setVersion(result.version)
      setSaved(true)
      await router.invalidate()
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : 'Settings could not be saved.',
      )
    } finally {
      setPending(false)
    }
  }

  const { uiExtensions, backendExtensions } = splitExtensions(extensions)
  const enabledFeatureCount = Object.values(s.features).filter(Boolean).length
  const enabledExtensionCount = uiExtensions.filter(
    (ext) => !s.disabledExtensions.includes(ext.name),
  ).length
  const healthyServices = environmentServices(services ?? []).filter(
    (svc) => serviceHealthTone(svc) === 'ok',
  ).length
  const totalServices = environmentServices(services ?? []).length

  const tabs = [
    {
      id: 'features' as const,
      label: 'Features & extensions',
      meta: `${enabledFeatureCount + enabledExtensionCount} active`,
      Icon: PuzzleIcon,
    },
    {
      id: 'policies' as const,
      label: 'Governance & alerts',
      meta: 'SLAs · maintenance · audit',
      Icon: ShieldCheckIcon,
    },
    {
      id: 'health' as const,
      label: 'Connections & health',
      meta: totalServices ? `${healthyServices}/${totalServices} healthy` : env,
      Icon: ActivityIcon,
    },
  ]

  return (
    <SettingsFrame
      header={
        <PageHeader
          title="Settings"
          meta={
            <>
              Lakehouse · <Mono>{env}</Mono>
            </>
          }
          actions={
            <SettingsHeaderActions
              pending={pending}
              dirty={dirty}
              saved={saved}
              loaded={loaded?.settings}
              version={version}
              onDiscard={() => {
                setS(savedS)
                setError(null)
              }}
              onSave={save}
            />
          }
        />
      }
    >
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
        <SettingsTabBar tabs={tabs} tab={tab} dirty={dirty} onSelect={setTab} />

        <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-4 lg:px-6 lg:py-5">
          {error ? (
            <div
              role="alert"
              className="rounded-lg border border-destructive/40 bg-destructive/5 px-4 py-3 text-sm text-destructive"
            >
              {error}
            </div>
          ) : null}
          {tab !== 'health' ? (
            <ReadinessAlertBanner readiness={readiness} />
          ) : null}

          <SettingsTabContent
            tab={tab}
            env={env}
            s={s}
            set={set}
            loaded={Boolean(loaded)}
            uiExtensions={uiExtensions}
            backendExtensions={backendExtensions}
            environmentBinding={environmentBinding}
            services={services}
            readiness={readiness}
            healthyServices={healthyServices}
            totalServices={totalServices}
            onToggleFeature={toggleFeature}
            onToggleExtension={toggleExtension}
          />
        </div>
      </div>
    </SettingsFrame>
  )
}

function SettingsTabContent({
  tab,
  env,
  s,
  set,
  loaded,
  uiExtensions,
  backendExtensions,
  environmentBinding,
  services,
  readiness,
  healthyServices,
  totalServices,
  onToggleFeature,
  onToggleExtension,
}: {
  tab: SettingsTab
  env: Awaited<ReturnType<typeof getShell>>['env']
  s: Settings
  set: <TKey extends keyof Settings>(key: TKey, value: Settings[TKey]) => void
  loaded: boolean
  uiExtensions: Array<InstalledExtension>
  backendExtensions: Array<InstalledExtension>
  environmentBinding: Awaited<ReturnType<typeof getShell>>['environmentBinding']
  services: ObservatoryServiceList['items'] | null
  readiness: Awaited<
    ReturnType<typeof optionalRead<Awaited<ReturnType<typeof getReadiness>>>>
  >
  healthyServices: number
  totalServices: number
  onToggleFeature: (key: keyof WorkspaceFeatures, enabled: boolean) => void
  onToggleExtension: (name: string, enabled: boolean) => void
}) {
  if (tab === 'features') {
    return (
      <FeaturesTab
        env={env}
        s={s}
        loaded={loaded}
        uiExtensions={uiExtensions}
        backendExtensions={backendExtensions}
        environmentBinding={environmentBinding}
        healthyServices={healthyServices}
        totalServices={totalServices}
        onToggleFeature={onToggleFeature}
        onToggleExtension={onToggleExtension}
      />
    )
  }
  if (tab === 'policies') {
    return <PoliciesTab s={s} set={set} />
  }
  return (
    <div className="flex flex-col gap-4">
      <EnvironmentBindingCard env={env} binding={environmentBinding} />
      <ServiceHealthCard services={services} />
      <FeatureReadinessCard readiness={readiness} />
    </div>
  )
}

function FeaturesTab({
  env,
  s,
  loaded,
  uiExtensions,
  backendExtensions,
  environmentBinding,
  healthyServices,
  totalServices,
  onToggleFeature,
  onToggleExtension,
}: {
  env: Awaited<ReturnType<typeof getShell>>['env']
  s: Settings
  loaded: boolean
  uiExtensions: Array<InstalledExtension>
  backendExtensions: Array<InstalledExtension>
  environmentBinding: Awaited<ReturnType<typeof getShell>>['environmentBinding']
  healthyServices: number
  totalServices: number
  onToggleFeature: (key: keyof WorkspaceFeatures, enabled: boolean) => void
  onToggleExtension: (name: string, enabled: boolean) => void
}) {
  const activeUiExtensions = uiExtensions.filter(
    (ext) => !s.disabledExtensions.includes(ext.name),
  )
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <SettingsCard
        title="Workspace features"
        description="Turn optional Observatory surfaces on or off for this workspace. Disabled features are hidden from navigation until re-enabled."
      >
        <div className="flex flex-col">
          {featureDefinitions.map(({ key, title, description, hint, Icon }) => {
            const enabled = s.features[key]
            return (
              <ToggleRow
                key={key}
                icon={<Icon className="size-4" strokeWidth={1.7} />}
                title={title}
                badge={
                  <StatusPill tone={enabled ? 'ok' : 'neutral'}>
                    {enabled ? 'Enabled' : 'Hidden'}
                  </StatusPill>
                }
                description={
                  <>
                    {description}
                    {hint ? (
                      <span className="mt-1 block text-xs text-text-3">
                        {hint}
                      </span>
                    ) : null}
                  </>
                }
                checked={enabled}
                disabled={!loaded}
                onCheckedChange={(v) => onToggleFeature(key, v)}
              />
            )
          })}
        </div>
      </SettingsCard>

      <div className="flex flex-col gap-4">
        <SettingsCard
          title="Installed extensions"
          description="Packaged UI plugins discovered from phlo-api. Toggle an extension off to remove it from the sidebar and Quick Actions."
        >
          {uiExtensions.length === 0 ? (
            <div className="rounded-lg border border-dashed border-border px-4 py-6 text-center text-sm text-muted-foreground">
              No packaged UI extensions are installed in this stack.
            </div>
          ) : (
            <div className="flex flex-col">
              {uiExtensions.map((ext) => {
                const enabled = !s.disabledExtensions.includes(ext.name)
                const navTitle = ext.manifest.ui?.nav?.[0]?.title ?? ext.name
                const routePath =
                  ext.manifest.ui?.routes?.[0]?.path ??
                  `/extensions/${ext.name}`
                return (
                  <ToggleRow
                    key={ext.name}
                    icon={<PuzzleIcon className="size-4" strokeWidth={1.7} />}
                    title={navTitle}
                    badge={
                      <>
                        <Mono className="rounded border border-border bg-soft px-1.5 py-px text-[11px] text-muted-foreground">
                          v{ext.manifest.version}
                        </Mono>
                        <StatusPill tone={enabled ? 'ok' : 'neutral'}>
                          {enabled ? 'Active' : 'Disabled'}
                        </StatusPill>
                      </>
                    }
                    description={
                      <>
                        Extension <Mono>{ext.name}</Mono> mounted at{' '}
                        <Mono>{routePath}</Mono>.
                      </>
                    }
                    checked={enabled}
                    disabled={!loaded}
                    onCheckedChange={(v) => onToggleExtension(ext.name, v)}
                  />
                )
              })}
            </div>
          )}

          {backendExtensions.length > 0 ? (
            <details className="border-t border-line-soft pt-3 text-xs text-muted-foreground">
              <summary className="cursor-pointer hover:text-foreground">
                {backendExtensions.length} service extensions without UI modules
              </summary>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {backendExtensions.map((ext) => (
                  <span
                    key={ext.name}
                    className="inline-flex items-center gap-1.5 rounded-md border border-border bg-soft px-2 py-0.5 font-mono text-[11.5px]"
                  >
                    {ext.name}
                    <span className="text-text-3">v{ext.manifest.version}</span>
                  </span>
                ))}
              </div>
            </details>
          ) : null}
        </SettingsCard>

        <ExtensionSettingsPanels env={env} extensions={activeUiExtensions} />

        <SettingsCard
          title="Environment summary"
          description="Quick snapshot of the active environment binding and health."
        >
          <div className="grid grid-cols-2 gap-3">
            <div className="rounded-lg border border-line-soft bg-soft/60 px-3 py-2.5">
              <div className="text-xs text-muted-foreground">Nessie branch</div>
              <div className="mt-0.5 font-mono text-sm font-medium text-foreground">
                {environmentBinding.nessieRef ?? '—'}
              </div>
            </div>
            <div className="rounded-lg border border-line-soft bg-soft/60 px-3 py-2.5">
              <div className="text-xs text-muted-foreground">
                Services healthy
              </div>
              <div className="mt-0.5 flex items-center gap-1.5 text-sm font-medium text-foreground">
                <Dot
                  tone={
                    totalServices > 0 && healthyServices === totalServices
                      ? 'ok'
                      : 'warn'
                  }
                />
                {totalServices
                  ? `${healthyServices} of ${totalServices}`
                  : 'Unavailable'}
              </div>
            </div>
          </div>
        </SettingsCard>
      </div>
    </div>
  )
}

function PoliciesTab({
  s,
  set,
}: {
  s: Settings
  set: <TKey extends keyof Settings>(key: TKey, value: Settings[TKey]) => void
}) {
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <SettingsCard
        title="Freshness targets"
        description="Layer defaults apply when an asset has no declared SLA or incident-policy override. Missing observations remain unknown."
      >
        {(['bronze', 'silver', 'gold'] as const).map((l) => (
          <NumberRow
            key={l}
            label={
              <span className="flex items-center gap-2.5">
                <LayerSwatch layer={l} size="lg" />
                {l[0].toUpperCase() + l.slice(1)}
              </span>
            }
            labelWidth="w-[100px]"
            value={s.sla[l]}
            onChange={(v) => set('sla', { ...s.sla, [l]: v })}
            unit="min"
            placeholder="e.g. 60"
          />
        ))}
        <Split>
          <ToggleRow
            title="Open incident on SLA breach"
            description="Automatically create an incident when a table exceeds its freshness target."
            checked={s.openIncidentOnBreach}
            onCheckedChange={(v) => set('openIncidentOnBreach', v)}
          />
          <ToggleRow
            title="Hold downstream jobs"
            description="Pause downstream runs while an upstream dependency is stale."
            checked={s.holdDownstream}
            onCheckedChange={(v) => set('holdDownstream', v)}
          />
        </Split>
      </SettingsCard>

      <SettingsCard
        title="Alerts"
        description="Uses configured alert providers. Digests run on the orchestrator's alert schedule in UTC; owner and consumer delivery require configured recipients."
      >
        <TextRow
          label="Chat channel"
          labelWidth="w-[110px]"
          value={s.chat}
          onChange={(v) => set('chat', v)}
          placeholder="#data-platform"
        />
        <TextRow
          label="Email digest"
          labelWidth="w-[110px]"
          value={s.digest}
          onChange={(v) => set('digest', v)}
          placeholder="Daily at 08:00"
        />
        <Split>
          <ToggleRow
            title="Notify asset owners"
            description="Send direct alerts to declared owners on failures or breaches."
            checked={s.notifyOwners}
            onCheckedChange={(v) => set('notifyOwners', v)}
          />
          <ToggleRow
            title="Notify downstream consumers"
            description="Alert consumers when upstream tables they depend on become stale."
            checked={s.notifyConsumers}
            onCheckedChange={(v) => set('notifyConsumers', v)}
          />
        </Split>
      </SettingsCard>

      <SettingsCard
        title="Table maintenance"
        description="Evaluated nightly at 02:00 UTC by the orchestrator's bound policy schedule. Retention and orphan cleanup produce protected plans."
      >
        <NumberRow
          label="Target file size"
          labelWidth="w-[150px]"
          value={s.fileSize}
          onChange={(v) => set('fileSize', v)}
          unit="MB"
          placeholder="256"
        />
        <NumberRow
          label="Expire snapshots after"
          labelWidth="w-[150px]"
          value={s.expireDays}
          onChange={(v) => set('expireDays', v)}
          unit="days"
          placeholder="30"
        />
        <TextRow
          label="Orphan file cleanup"
          labelWidth="w-[150px]"
          value={s.orphan}
          onChange={(v) => set('orphan', v)}
          placeholder="Sundays 03:00"
        />
        <Split>
          <ToggleRow
            title="Keep tagged snapshots"
            description="Retain snapshots referenced by release tags (always protected by the table provider)."
            checked={s.keepTagged}
            onCheckedChange={(v) => set('keepTagged', v)}
          />
          <ToggleRow
            title="Compact nightly"
            description="Trigger compaction when a table accumulates 200+ small files."
            checked={s.compactNightly}
            onCheckedChange={(v) => set('compactNightly', v)}
          />
        </Split>
      </SettingsCard>

      <SettingsCard
        title="Audit & data integrity"
        description="Saved preferences only; branch protection and audit enforcement are configured by their owning services."
      >
        <ToggleRow
          title={
            <>
              Protect <Mono>main</Mono> from direct writes
            </>
          }
          checked={s.protectMain}
          onCheckedChange={(v) => set('protectMain', v)}
        />
        <ToggleRow
          title={
            <>
              Require merge reason on <Mono>main</Mono>
            </>
          }
          checked={s.requireReason}
          onCheckedChange={(v) => set('requireReason', v)}
        />
        <ToggleRow
          title="Require e-signature for release tags"
          checked={s.signTags}
          onCheckedChange={(v) => set('signTags', v)}
        />
        <ToggleRow
          title="Require second reviewer for gold merges"
          checked={s.secondReviewer}
          onCheckedChange={(v) => set('secondReviewer', v)}
        />
        <div className="border-t border-line-soft pt-3">
          <TextRow
            label="Keep audit log for"
            labelWidth="w-[150px]"
            value={s.retention}
            onChange={(v) => set('retention', v)}
            unit="years"
            placeholder="7"
            narrow
            mono
          />
        </div>
      </SettingsCard>
    </div>
  )
}

function ServiceHealthCard({
  services,
}: {
  services: ObservatoryServiceList['items'] | null
}) {
  return (
    <SettingsCard
      title="Service health"
      description="Environment-bound health checks. Connection strings and credentials stay on the server."
      inline
      className="gap-2"
    >
      <div className="flex flex-col">
        {services === null ? (
          <PanelUnavailable
            title="Services"
            message="Service observations could not be loaded."
          />
        ) : (
          environmentServices(services).map((service) => (
            <ConnectionRow
              key={service.id}
              name={connectionNames[service.id] ?? service.id}
              service={service}
              detail={
                service.response_time_seconds == null
                  ? undefined
                  : `${service.response_time_seconds.toFixed(3)} s`
              }
            />
          ))
        )}
      </div>
    </SettingsCard>
  )
}

function ReadinessAlertBanner({
  readiness,
}: {
  readiness: Awaited<
    ReturnType<typeof optionalRead<Awaited<ReturnType<typeof getReadiness>>>>
  >
}) {
  if (readiness.state !== 'available') return null
  const issues = Object.entries(readiness.data.capabilities).flatMap(
    ([name, checks]) =>
      checks
        .filter((check) => check.state !== 'ready')
        .map((check) => ({ name, check })),
  )
  if (!issues.length) return null
  return (
    <div className="flex flex-col gap-2">
      {issues.map(({ name, check }, index) => (
        <div key={`${name}:${index}`} className="flex flex-col gap-1">
          <h3 className="m-0 text-sm font-medium">
            {name.replaceAll('_', ' ')}
          </h3>
          <PanelUnavailable
            title={name.replaceAll('_', ' ')}
            status={check.state}
            message={`${check.message} ${check.remediation}\nReason: ${check.reason_code}.`}
          />
        </div>
      ))}
    </div>
  )
}

function FeatureReadinessCard({
  readiness,
}: {
  readiness: Awaited<
    ReturnType<typeof optionalRead<Awaited<ReturnType<typeof getReadiness>>>>
  >
}) {
  return (
    <SettingsCard
      title="Feature readiness"
      description="Read-only dependency observations across orchestration, incidents, query preview, and storage."
    >
      {readiness.state === 'unavailable' ? (
        <PanelUnavailable title="Feature readiness" message={readiness.error} />
      ) : (
        <>
          <p className="m-0 text-xs text-muted-foreground">
            Observed <Mono>{readiness.data.observed_at}</Mono> · Reference:{' '}
            <Mono>{readiness.data.correlation_id}</Mono>
          </p>
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
            {Object.entries(readiness.data.capabilities).map(
              ([name, checks]) => (
                <div
                  key={name}
                  className="rounded-lg border border-line-soft bg-soft/40 p-3"
                >
                  {name === 'query_preview' ? (
                    <QueryPreviewStatus checks={checks} />
                  ) : (
                    <div className="flex flex-col gap-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <h3 className="m-0 text-sm font-medium capitalize">
                          {name.replaceAll('_', ' ')}
                        </h3>
                        <StatusPill
                          tone={
                            checks.every((c) => c.state === 'ready')
                              ? 'ok'
                              : 'warn'
                          }
                        >
                          {checks.every((c) => c.state === 'ready')
                            ? 'Ready'
                            : 'Attention'}
                        </StatusPill>
                      </div>
                      {checks.map((check, index) =>
                        check.state === 'ready' ? (
                          <p
                            key={index}
                            className="m-0 text-xs text-muted-foreground"
                          >
                            {check.message}
                          </p>
                        ) : (
                          <PanelUnavailable
                            key={index}
                            title={name.replaceAll('_', ' ')}
                            status={check.state}
                            message={`${check.message} ${check.remediation}\nReason: ${check.reason_code}.`}
                          />
                        ),
                      )}
                    </div>
                  )}
                </div>
              ),
            )}
          </div>
        </>
      )}
    </SettingsCard>
  )
}

function EnvironmentBindingCard({
  env,
  binding,
}: {
  env: Awaited<ReturnType<typeof getShell>>['env']
  binding: Awaited<ReturnType<typeof getShell>>['environmentBinding']
}) {
  return (
    <SettingsCard
      title={`Where ${env} connects`}
      description="The job definitions and table reference used in this environment."
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <dl className="m-0 flex min-w-0 flex-col gap-1 rounded-lg border border-line-soft bg-soft/40 p-3">
          <dt className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <SlidersHorizontalIcon className="size-3.5" /> Orchestrator code
            location
          </dt>
          <dd className="m-0 break-all font-mono text-sm font-medium">
            {binding.dagsterLocation ?? 'Not reported by the API'}
          </dd>
        </dl>
        <dl className="m-0 flex min-w-0 flex-col gap-1 rounded-lg border border-line-soft bg-soft/40 p-3">
          <dt className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <DatabaseIcon className="size-3.5" /> Nessie reference
          </dt>
          <dd className="m-0 break-all font-mono text-sm font-medium">
            {binding.nessieRef ?? 'Not reported by the API'}
          </dd>
        </dl>
      </div>
      <details className="border-t border-line-soft pt-3 text-sm">
        <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
          Deployment details
        </summary>
        <p className="mt-2 mb-0 text-muted-foreground">
          Environments and their default selection come from{' '}
          <code>environments</code> and <code>default_environment</code> in the
          project&apos;s <code>phlo.yaml</code>. This page cannot create
          environments or provision containers.
        </p>
      </details>
    </SettingsCard>
  )
}

function SettingsCard({
  title,
  description,
  inline,
  className,
  children,
}: {
  title: React.ReactNode
  description: React.ReactNode
  inline?: boolean
  className?: string
  children: React.ReactNode
}) {
  return (
    <section
      className={cn(
        'flex flex-col gap-3 rounded-xl border border-border-card bg-card px-4 py-4 lg:px-5 lg:py-[18px]',
        className,
      )}
    >
      <div
        className={cn(
          'flex gap-x-2.5 gap-y-0.5',
          inline ? 'flex-wrap items-baseline pb-1' : 'flex-col',
        )}
      >
        <CardTitle>{title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </div>
      {children}
    </section>
  )
}

function Split({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1 border-t border-line-soft pt-3">
      {children}
    </div>
  )
}

function NumberRow(props: {
  label: React.ReactNode
  labelWidth: string
  value: string
  onChange: (v: string) => void
  unit: string
  placeholder?: string
}) {
  return <TextRow {...props} narrow mono inputMode="numeric" />
}

function TextRow({
  label,
  labelWidth,
  value,
  onChange,
  unit,
  placeholder,
  narrow,
  mono,
  inputMode,
}: {
  label: React.ReactNode
  labelWidth: string
  value: string
  onChange: (v: string) => void
  unit?: string
  placeholder?: string
  narrow?: boolean
  mono?: boolean
  inputMode?: 'numeric'
}) {
  return (
    <Field className="flex-row items-center gap-2.5">
      <FieldLabel
        className={cn('shrink-0 text-sm font-normal text-text-2', labelWidth)}
      >
        {label}
      </FieldLabel>
      <Input
        value={value}
        placeholder={placeholder}
        inputMode={inputMode}
        onChange={(e) => onChange(e.target.value)}
        className={cn(
          'h-10 sm:h-8',
          narrow ? 'w-[84px]' : 'min-w-0 flex-1',
          mono && 'font-mono text-[13.5px]',
        )}
      />
      {unit ? (
        <span className="text-[13px] text-muted-foreground">{unit}</span>
      ) : null}
    </Field>
  )
}

function ConnectionRow({
  name,
  service,
  detail,
}: {
  name: string
  service: ObservatoryServiceList['items'][number]
  detail?: string
}) {
  const router = useRouter()
  const [testing, setTesting] = React.useState(false)
  const state = serviceHealthLabel(service)
  const source =
    service.detail ??
    (service.health_origin
      ? `Health host: ${service.health_origin}`
      : service.reason?.startsWith('docker_')
        ? 'Container health check'
        : 'Environment health check')
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 border-t border-line-soft py-2.5 md:h-11 md:grid-cols-[150px_minmax(0,1fr)_190px_64px] md:py-0">
      <span className="text-sm font-medium">{name}</span>
      <span
        className="col-start-1 row-start-2 truncate text-[13px] text-muted-foreground md:col-start-auto md:row-start-auto"
        title={source}
      >
        {source}
      </span>
      <span
        className="col-start-1 row-start-3 flex items-center gap-2 text-[13.5px] md:col-start-auto md:row-start-auto"
        aria-live="polite"
      >
        <Dot tone={serviceHealthTone(service)} />
        {state}
        {detail ? (
          <span className="text-[13px] text-muted-foreground">· {detail}</span>
        ) : null}
      </span>
      <Button
        variant="outline"
        size="sm"
        className="col-start-2 row-span-3 row-start-1 h-10 md:col-start-auto md:row-span-1 md:row-start-auto md:h-7"
        disabled={testing}
        aria-label={`Refresh ${name} health check`}
        onClick={async () => {
          setTesting(true)
          try {
            await router.invalidate()
          } finally {
            setTesting(false)
          }
        }}
      >
        {testing ? <Loader2Icon className="animate-spin" /> : 'Refresh'}
      </Button>
    </div>
  )
}
