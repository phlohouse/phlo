/** Translates, validates, and persists Observatory administration settings. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { PhloApiError, phloApi } from './client'
import { forAdmins } from './host'

const settingValueSchema = z.union([
  z.string(),
  z.number().finite(),
  z.boolean(),
  z.null(),
])
const adminSettingsSchema = z.object({
  version: z.number().int().nonnegative(),
  values: z.record(z.string(), settingValueSchema),
})
export { adminSettingsSchema }

export const workspaceFeaturesSchema = z.object({
  notebooks: z.boolean(),
  dataProducts: z.boolean(),
  metrics: z.boolean(),
  query: z.boolean(),
  reports: z.boolean(),
  transform: z.boolean(),
})
export type WorkspaceFeatures = z.infer<typeof workspaceFeaturesSchema>

export const defaultWorkspaceFeatures: WorkspaceFeatures = {
  notebooks: true,
  dataProducts: true,
  metrics: true,
  query: true,
  reports: true,
  transform: true,
}

const wholeNumber = (max: number) =>
  z
    .string()
    .refine(
      (value) =>
        value === '' ||
        (/^[0-9]+$/.test(value) && Number(value) >= 1 && Number(value) <= max),
      `Use a whole number between 1 and ${max}, or leave empty.`,
    )
const cadence = z
  .string()
  .refine(
    (value) =>
      value === '' ||
      /^(Daily|Weekdays|Sundays) (at )?([01][0-9]|2[0-3]):[0-5][0-9]$/.test(
        value,
      ),
    'Use Daily, Weekdays or Sundays followed by HH:MM.',
  )

export const settingsSchema = z.object({
  sla: z.object({
    bronze: wholeNumber(525600),
    silver: wholeNumber(525600),
    gold: wholeNumber(525600),
  }),
  openIncidentOnBreach: z.boolean(),
  holdDownstream: z.boolean(),
  chat: z
    .string()
    .max(120)
    .refine(
      (value) => value === '' || /^#[^\s]+$/.test(value),
      'Use a chat channel such as #data-platform.',
    ),
  digest: cadence,
  notifyOwners: z.boolean(),
  notifyConsumers: z.boolean(),
  fileSize: wholeNumber(4096),
  expireDays: wholeNumber(3650),
  orphan: cadence,
  keepTagged: z.boolean(),
  compactNightly: z.boolean(),
  protectMain: z.boolean(),
  requireReason: z.boolean(),
  signTags: z.boolean(),
  secondReviewer: z.boolean(),
  retention: wholeNumber(100),
  features: workspaceFeaturesSchema,
  disabledExtensions: z.array(z.string()),
})
export type Settings = z.infer<typeof settingsSchema>

export const emptySettings: Settings = {
  sla: { bronze: '', silver: '', gold: '' },
  openIncidentOnBreach: false,
  holdDownstream: false,
  chat: '',
  digest: '',
  notifyOwners: false,
  notifyConsumers: false,
  fileSize: '',
  expireDays: '',
  orphan: '',
  keepTagged: false,
  compactNightly: false,
  protectMain: false,
  requireReason: false,
  signTags: false,
  secondReviewer: false,
  retention: '',
  features: { ...defaultWorkspaceFeatures },
  disabledExtensions: [],
}

const prefix = 'observatory.settings.'
const keys = {
  bronze: `${prefix}freshness.bronze_minutes`,
  silver: `${prefix}freshness.silver_minutes`,
  gold: `${prefix}freshness.gold_minutes`,
  openIncidentOnBreach: `${prefix}freshness.open_incident_on_breach`,
  holdDownstream: `${prefix}freshness.hold_downstream`,
  chat: `${prefix}alerts.chat_channel`,
  digest: `${prefix}alerts.email_digest`,
  notifyOwners: `${prefix}alerts.notify_owners`,
  notifyConsumers: `${prefix}alerts.notify_consumers`,
  fileSize: `${prefix}maintenance.target_file_size_mb`,
  expireDays: `${prefix}maintenance.expire_snapshots_days`,
  orphan: `${prefix}maintenance.orphan_cleanup`,
  keepTagged: `${prefix}maintenance.keep_tagged_snapshots`,
  compactNightly: `${prefix}maintenance.compact_nightly`,
  protectMain: `${prefix}audit.protect_main`,
  requireReason: `${prefix}audit.require_merge_reason`,
  signTags: `${prefix}audit.sign_release_tags`,
  secondReviewer: `${prefix}audit.second_gold_reviewer`,
  retention: `${prefix}audit.retention_years`,
  featureNotebooks: `${prefix}features.notebooks`,
  featureDataProducts: `${prefix}features.data_products`,
  featureMetrics: `${prefix}features.metrics`,
  featureQuery: `${prefix}features.query`,
  featureReports: `${prefix}features.reports`,
  featureTransform: `${prefix}features.transform`,
  disabledExtensions: `${prefix}extensions.disabled`,
} as const

export function decodeWorkspaceFeatureState(
  values: Record<string, string | number | boolean | null>,
): { features: WorkspaceFeatures; disabledExtensions: Array<string> } {
  const defaultTrue = (key: string) => values[key] !== false
  const disabledValue = values[keys.disabledExtensions]
  const rawDisabled = typeof disabledValue === 'string' ? disabledValue : ''
  const disabledExtensions = rawDisabled
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
  return {
    features: {
      notebooks: defaultTrue(keys.featureNotebooks),
      dataProducts: defaultTrue(keys.featureDataProducts),
      metrics: defaultTrue(keys.featureMetrics),
      query: defaultTrue(keys.featureQuery),
      reports: defaultTrue(keys.featureReports),
      transform: defaultTrue(keys.featureTransform),
    },
    disabledExtensions,
  }
}

function decode(
  values: Record<string, string | number | boolean | null>,
): Settings {
  const text = (key: string) =>
    typeof values[key] === 'string'
      ? values[key]
      : typeof values[key] === 'number'
        ? String(values[key])
        : ''
  const flag = (key: string) => values[key] === true
  return {
    sla: {
      bronze: text(keys.bronze),
      silver: text(keys.silver),
      gold: text(keys.gold),
    },
    openIncidentOnBreach: flag(keys.openIncidentOnBreach),
    holdDownstream: flag(keys.holdDownstream),
    chat: text(keys.chat),
    digest: text(keys.digest),
    notifyOwners: flag(keys.notifyOwners),
    notifyConsumers: flag(keys.notifyConsumers),
    fileSize: text(keys.fileSize),
    expireDays: text(keys.expireDays),
    orphan: text(keys.orphan),
    keepTagged: flag(keys.keepTagged),
    compactNightly: flag(keys.compactNightly),
    protectMain: flag(keys.protectMain),
    requireReason: flag(keys.requireReason),
    signTags: flag(keys.signTags),
    secondReviewer: flag(keys.secondReviewer),
    retention: text(keys.retention),
    ...decodeWorkspaceFeatureState(values),
  }
}

function encode(settings: Settings): Record<string, string | boolean> {
  return {
    [keys.bronze]: settings.sla.bronze,
    [keys.silver]: settings.sla.silver,
    [keys.gold]: settings.sla.gold,
    [keys.openIncidentOnBreach]: settings.openIncidentOnBreach,
    [keys.holdDownstream]: settings.holdDownstream,
    [keys.chat]: settings.chat,
    [keys.digest]: settings.digest,
    [keys.notifyOwners]: settings.notifyOwners,
    [keys.notifyConsumers]: settings.notifyConsumers,
    [keys.fileSize]: settings.fileSize,
    [keys.expireDays]: settings.expireDays,
    [keys.orphan]: settings.orphan,
    [keys.keepTagged]: settings.keepTagged,
    [keys.compactNightly]: settings.compactNightly,
    [keys.protectMain]: settings.protectMain,
    [keys.requireReason]: settings.requireReason,
    [keys.signTags]: settings.signTags,
    [keys.secondReviewer]: settings.secondReviewer,
    [keys.retention]: settings.retention,
    [keys.featureNotebooks]: settings.features.notebooks,
    [keys.featureDataProducts]: settings.features.dataProducts,
    [keys.featureMetrics]: settings.features.metrics,
    [keys.featureQuery]: settings.features.query,
    [keys.featureReports]: settings.features.reports,
    [keys.featureTransform]: settings.features.transform,
    [keys.disabledExtensions]: settings.disabledExtensions.join(','),
  }
}

function settingsError(error: unknown): never {
  const status = error instanceof PhloApiError ? error.status : null
  if (status === 403)
    throw new Error(
      'Permission denied. An admin session is required to manage settings.',
    )
  if (status === 401)
    throw new Error('Your authenticated session has expired. Sign in again.')
  if (status === 409)
    throw new Error(
      'Someone else changed the settings. This page has them now, with your changes still in it. Look again, then save.',
    )
  throw error
}

/** Null for someone who may not see them. */
export const getSettings = createServerFn({ method: 'GET' }).handler(
  async () => {
    try {
      const result = await forAdmins(
        phloApi('api/v1/admin/settings', adminSettingsSchema),
      )
      return (
        result && { version: result.version, settings: decode(result.values) }
      )
    } catch (error) {
      return settingsError(error)
    }
  },
)

const saveInputSchema = z.object({
  expectedVersion: z.number().int().nonnegative(),
  settings: settingsSchema,
  idempotencyKey: z.string().min(1),
})

export const saveSettings = createServerFn({ method: 'POST' })
  .validator(saveInputSchema)
  .handler(async ({ data }) => {
    try {
      const current = await phloApi(
        'api/v1/admin/settings',
        adminSettingsSchema,
      )
      const result = await phloApi(
        'api/v1/admin/settings',
        adminSettingsSchema,
        {
          method: 'PUT',
          idempotencyKey: data.idempotencyKey,
          body: {
            expected_version: data.expectedVersion,
            values: { ...current.values, ...encode(data.settings) },
          },
        },
      )
      return { version: result.version, settings: decode(result.values) }
    } catch (error) {
      return settingsError(error)
    }
  })
