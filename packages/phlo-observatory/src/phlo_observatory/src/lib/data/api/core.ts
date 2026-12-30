/** Server functions for data shared by the app shell. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { readHostHealth } from './host'
import { incidentSchema } from './incidents'
import { readActivity } from './activity'
import { getActionAvailability } from './action-availability'
import { readWaiting } from './requests'
import { extensionListSchema } from './extensions'
import {
  adminSettingsSchema,
  decodeWorkspaceFeatureState,
  defaultWorkspaceFeatures,
} from './settings'
import {
  PhloApiError,
  environmentSchema,
  optionalRead,
  orSignIn,
  phloApi,
  servicesSchema,
} from './client'

/** Optional admin-scoped shell reads degrade on 403 so non-admin viewers still load the shell. */
async function optionalPermittedRead<T>(request: Promise<T>) {
  try {
    return { state: 'available' as const, data: await request }
  } catch (error) {
    if (error instanceof PhloApiError && error.status === 401) throw error
    return {
      state: 'unavailable' as const,
      // Not a fault: the person, or the role they work in, may not read it.
      denied: error instanceof PhloApiError && error.status === 403,
      error:
        error instanceof Error ? error.message : 'phlo API is unavailable.',
    }
  }
}

const incidentsPageSchema = z.object({
  env: environmentSchema,
  items: z.array(incidentSchema),
  next_cursor: z.string().nullable(),
})

/** What the app shell needs to know. */
export type Known = {
  environments: Exclude<
    Awaited<ReturnType<typeof getEnvironments>>,
    { signInAt: string }
  >
  shell: Awaited<ReturnType<typeof getShell>>
}

/** What is there before anyone answered: nobody, nowhere, with nothing to show. */
export const nothingKnown = (env: string): Known => ({
  environments: {
    items: [],
    selected: env,
    timezone: 'UTC',
    audited: false,
    capability_pages: [],
    promotion_source_environment: null,
  },
  shell: {
    env,
    availability: null,
    extensions: [],
    workspaceFeatures: defaultWorkspaceFeatures,
    activity: null,
    services: null,
    health: null,
    asked: 0,
    panelErrors: [],
    environmentBinding: { dagsterLocation: null, nessieRef: null },
    me: {
      subject: '',
      email: null,
      principal_type: 'unknown',
      roles: [],
      role: null,
      usable_roles: [],
      permissions: {},
    },
    incidents: null,
  },
})

/** The environments and the one to show, or where someone who is not signed in has to go. */
export const getEnvironments = createServerFn({ method: 'GET' })
  .validator(z.string())
  .handler(async ({ data: selected }) => {
    const { signInAt, answers } = await orSignIn(
      Promise.all([
        phloApi(
          'api/v1/environments',
          z.object({
            items: z
              .array(
                z.object({
                  env: environmentSchema,
                  status: z.enum(['available', 'unavailable']),
                }),
              )
              .min(1),
            default_environment: environmentSchema.nullable().optional(),
            promotion_source_environment: environmentSchema
              .nullable()
              .optional(),
            timezone: z.string(),
            audited: z.boolean(),
            capability_pages: z.array(
              z.object({
                page: z.enum([
                  'branches',
                  'staging',
                  'checked_first',
                  'reports',
                  'query',
                  'notebooks',
                  'models',
                  'changes',
                ]),
                provider: z.string().nullable(),
                actions: z.array(z.string()),
              }),
            ),
          }),
        ),
        phloApi(
          'api/v1/me',
          z.object({
            permissions: z.record(environmentSchema, z.array(z.string())),
          }),
        ),
      ]),
    )
    if (!answers) return { signInAt }
    const [discovery, me] = answers
    if (
      Object.hasOwn(me.permissions, selected) &&
      !discovery.items.some((item) => item.env === selected)
    ) {
      throw new Error(
        'phlo API access denied (403). This environment is configured but not permitted.',
      )
    }
    const fallback =
      discovery.items.find(
        (item) => item.env === discovery.default_environment,
      ) ?? discovery.items[0]
    if (!fallback) throw new Error('No authorized environment is configured.')
    return {
      ...discovery,
      selected: discovery.items.some((item) => item.env === selected)
        ? selected
        : fallback.env,
    }
  })

const roleChoiceSchema = z.object({
  role: z.string().nullable(),
  roles: z.array(z.string()),
})

/** What USE ROLE asks for, once the API agrees that this person has that role. */
export const readRoleChange = createServerFn({ method: 'POST' })
  .validator(z.object({ sql: z.string().min(1).max(1000) }))
  .handler(({ data }) =>
    phloApi('api/v1/me/role', roleChoiceSchema, {
      method: 'POST',
      body: { sql: data.sql },
      // From any role you can go to another one of yours.
      role: null,
    }),
  )

export const getShell = createServerFn({ method: 'GET' })
  .validator(environmentSchema)
  .handler(async ({ data: env }) => {
    const [
      activity,
      serviceList,
      me,
      incidents,
      availability,
      extensions,
      adminSettings,
      health,
      asked,
    ] = await Promise.all([
      optionalPermittedRead(readActivity(env, '24h')),
      optionalPermittedRead(
        phloApi(`api/v1/services?env=${env}`, servicesSchema, { env }),
      ),
      phloApi(
        'api/v1/me',
        z.object({
          subject: z.string(),
          email: z.string().nullable(),
          principal_type: z.string(),
          roles: z.array(z.string()),
          role: z.string().nullable(),
          usable_roles: z.array(z.string()),
          permissions: z.record(z.string(), z.array(z.string())),
        }),
      ),
      optionalPermittedRead(
        phloApi(`api/v1/incidents?env=${env}&limit=100`, incidentsPageSchema, {
          env,
        }),
      ),
      optionalRead(getActionAvailability({ data: { env } })),
      optionalPermittedRead(phloApi('/api/v1/extensions', extensionListSchema)),
      optionalPermittedRead(
        phloApi('api/v1/admin/settings', adminSettingsSchema),
      ),
      // Every page asks, so this must not keep the computer looking all day.
      optionalPermittedRead(readHostHealth(env, false)),
      optionalPermittedRead(readWaiting(env)),
    ])
    const workspaceFeatures =
      adminSettings.state === 'available'
        ? decodeWorkspaceFeatureState(adminSettings.data.values).features
        : defaultWorkspaceFeatures
    return {
      env,
      availability:
        availability.state === 'available' ? availability.data : null,
      extensions: extensions.state === 'available' ? extensions.data.items : [],
      workspaceFeatures,
      activity: activity.state === 'available' ? activity.data : null,
      services:
        serviceList.state === 'available' ? serviceList.data.items : null,
      health: health.state === 'available' ? health.data : null,
      asked: asked.state === 'available' ? asked.data.waiting : 0,
      panelErrors: [activity, serviceList, incidents].flatMap(
        (result, index) =>
          result.state === 'unavailable' && !result.denied
            ? [
                {
                  panel: ['Runs', 'Services', 'Incidents'][index],
                  message: result.error,
                },
              ]
            : [],
      ),
      environmentBinding: {
        dagsterLocation:
          serviceList.state === 'available'
            ? (serviceList.data.dagster_location ?? null)
            : null,
        nessieRef:
          serviceList.state === 'available'
            ? (serviceList.data.nessie_ref ?? null)
            : null,
      },
      me,
      incidents:
        incidents.state === 'available'
          ? incidents.data.items.filter((item) => item.status !== 'resolved')
          : null,
    }
  })
