/** What the lakehouse's own computer sees of the services, and what it does for a page. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import {
  PhloApiError,
  aboutThePage,
  environmentSchema,
  optionalRead,
  orNotFound,
  phloApi,
} from './client'

/** One of the project's settings files, which can be split into several. */
export const fileChangeSchema = z.object({
  path: z.string(),
  before: z.string(),
  after: z.string(),
})
export type FileChange = z.infer<typeof fileChangeSchema>

export const stepStateSchema = z.enum([
  'worked',
  'running',
  'failed',
  'stopped',
  'coming',
  'not_reached',
])
export type StepState = z.infer<typeof stepStateSchema>

const goingSchema = z.object({
  steps: z.array(
    z.object({
      name: z.string(),
      about: z.string().nullable(),
      state: stepStateSchema,
      started_at: z.string().nullable(),
      seconds: z.number().nullable(),
      /** How long it took the last time. */
      usual_seconds: z.number().nullable(),
    }),
  ),
  services: z.array(
    z.object({
      name: z.string(),
      state: z.enum([
        'downloading',
        'stopping',
        'stopped',
        'starting',
        'ready',
        'finished',
        'failed',
      ]),
      at: z.string(),
    }),
  ),
  fetched_bytes: z.number().nullable(),
  fetching_bytes: z.number().nullable(),
  /** Whether these are all its steps, so that they can be counted. */
  all_known: z.boolean(),
  /** From 0 to 1. Null when nothing says how much there is to do. */
  share: z.number().nullable(),
  usual_seconds: z.number().nullable(),
  can_stop: z.boolean(),
  /** Someone asked for that, and it is not over yet. */
  stopping: z.boolean(),
})
export type Going = z.infer<typeof goingSchema>

export const jobSchema = z.object({
  id: z.string(),
  kind: z.string(),
  title: z.string(),
  details: z.record(z.string(), z.json()),
  asked_by: z.string(),
  asked_at: z.string(),
  state: z.enum([
    'waiting',
    'running',
    'done',
    'failed',
    'refused',
    'interrupted',
    'stopped',
  ]),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
  /** It is not over, and nobody is there to finish it. */
  left_alone: z.boolean(),
  said: z.string().nullable(),
  result: z.json(),
  /** Left out in lists for what is over. */
  going: goingSchema.nullable(),
})
export type HostJob = z.infer<typeof jobSchema>

export const jobWithLinesSchema = jobSchema.extend({
  lines: z.array(z.string()),
})
export type HostJobWithLines = z.infer<typeof jobWithLinesSchema>

export const helperSchema = z.object({
  running: z.boolean(),
  version: z.string().nullable(),
})

const jobsSchema = z.object({
  helper: helperSchema,
  items: z.array(jobSchema),
})
export type HostJobs = z.infer<typeof jobsSchema>

const markSchema = z.enum(['ok', 'warn', 'bad', 'off'])
const servicesSchema = z.object({
  seen_at: z.string().nullable(),
  items: z.array(
    z.object({
      service: z.string(),
      running: z.boolean(),
      mark: markSchema,
      about: z.string().nullable(),
      since: z.string().nullable(),
      memory_bytes: z.number().nullable(),
      memory_limit_bytes: z.number().nullable(),
      /** Little of the memory it may use is left. */
      close_to_limit: z.boolean(),
      /** Of one processor core, so two busy cores are 200. */
      cpu_percent: z.number().nullable(),
      needs: z.array(z.string()),
      /** Someone stopped it, so nothing is wrong with it. */
      stopped: z.boolean(),
      /** It runs, and a page may stop it. */
      can_stop: z.boolean(),
      /** The pages themselves need it, so they do not stop it. */
      carries_pages: z.boolean(),
      /** The last 24 hours by half hour, oldest first. */
      history: z.array(
        z.object({
          at: z.string(),
          mark: markSchema,
          memory_bytes: z.number().nullable(),
          cpu_percent: z.number().nullable(),
        }),
      ),
    }),
  ),
})
export type HostServices = z.infer<typeof servicesSchema>

/** Fine, getting full, as good as full, or not known. phlo decides, so every page says the same. */
export const healthMarkSchema = z.enum(['ok', 'warn', 'bad', 'unknown'])
const healthSchema = z.object({
  seen_at: z.string().nullable(),
  mark: healthMarkSchema,
  /** The computer first. There is a second one where containers run in a virtual machine. */
  machines: z.array(
    z.object({
      id: z.enum(['computer', 'containers']),
      mark: healthMarkSchema,
      cores: z.number().nullable(),
      memory: z.object({
        total_bytes: z.number().nullable(),
        used_bytes: z.number().nullable(),
        mark: healthMarkSchema,
      }),
      processor: z.object({
        /** Of all cores together, so 100 is everything there is. */
        percent: z.number().nullable(),
        mark: healthMarkSchema,
      }),
      disks: z.array(
        z.object({
          /** The disk with the project, or the one where containers keep their data. */
          id: z.enum(['project', 'containers']),
          total_bytes: z.number().nullable(),
          free_bytes: z.number().nullable(),
          mark: healthMarkSchema,
        }),
      ),
      /** The last 24 hours by half hour, oldest first. */
      history: z.array(
        z.object({
          at: z.string(),
          memory_bytes: z.number().nullable(),
          cpu_percent: z.number().nullable(),
          free_bytes: z.record(z.string(), z.number()),
        }),
      ),
    }),
  ),
})
export type HostHealth = z.infer<typeof healthSchema>

const alertsSchema = z.object({
  on: z.boolean(),
  /** The address, without what is secret in it, where phlo knows it. */
  to: z.string().nullable(),
  by_hand: z.boolean(),
  /** Whether they go to an address, and whether they show behind the bell. */
  away: z.boolean(),
  observatory: z.boolean(),
})
export type Alerts = z.infer<typeof alertsSchema>

export const inEnv = z.object({ env: environmentSchema })

/** What the computer saw when it last looked. It looks only while someone asks. */
export const lookSchema = <T extends z.ZodType>(result: T) =>
  z.object({
    helper: helperSchema,
    seen_at: z.string().nullable(),
    looking: z.boolean(),
    said: z.string().nullable(),
    result: result.nullable(),
  })

export const isOver = (job: HostJob) =>
  job.state !== 'waiting' && job.state !== 'running'

/** How long each service is up and its memory. Empty until the computer has looked. */
export const getHostServices = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(async ({ data: { env } }) => {
    const read = await optionalRead(
      phloApi('api/v1/host-services', servicesSchema, { env }),
    )
    return read.state === 'available' ? read.data : { seen_at: null, items: [] }
  })

const nothingSeen: HostHealth = { seen_at: null, mark: 'unknown', machines: [] }

/** How full the lakehouse's computer is. `look` has it read every few seconds from now on. */
export async function readHostHealth(
  env: z.infer<typeof environmentSchema>,
  look: boolean,
) {
  const read = await optionalRead(
    phloApi(`api/v1/host-health?look=${look}`, healthSchema, { env }),
  )
  return read.state === 'available' ? read.data : nothingSeen
}
export const getHostHealth = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) => readHostHealth(env, true))

/** The answer, or null for someone who may not see it. */
export async function forAdmins<T>(answer: Promise<T>): Promise<T | null> {
  try {
    return await answer
  } catch (error) {
    if (error instanceof PhloApiError && [401, 403].includes(error.status))
      return null
    throw error
  }
}

/** What the computer did lately, or null for someone who may not ask it for anything. */
export const getHostJobs = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    forAdmins(phloApi('api/v1/host-jobs', jobsSchema, { env })),
  )

/** Whether phlo tells someone when something goes wrong, or null for who may not see it. */
export const getAlerts = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    forAdmins(phloApi('api/v1/alerts', alertsSchema, { env })),
  )

/** One thing that a person fills in, as a package or an action asks for it. */
export const askedFieldSchema = z.object({
  name: z.string(),
  label: z.string(),
  kind: z.enum(['text', 'link', 'emails', 'port', 'password']),
  required: z.boolean(),
  default: z.string(),
  placeholder: z.string(),
  help: z.string().nullable(),
  help_url: z.string().nullable(),
})
export type AskedField = z.infer<typeof askedFieldSchema>
const alertPlaceSchema = z.object({
  name: z.string(),
  label: z.string(),
  fields: z.array(askedFieldSchema),
})
export type AlertPlace = z.infer<typeof alertPlaceSchema>
const placesSeen = lookSchema(z.object({ places: z.array(alertPlaceSchema) }))
export type AlertPlacesLook = z.infer<typeof placesSeen>

/** Where the installed packages can send alerts, or null for someone who may not see it. */
export const getAlertPlaces = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    forAdmins(phloApi('api/v1/host-looks/alerts.look', placesSeen, { env })),
  )

export const askHost = createServerFn({ method: 'POST' })
  .validator(
    inEnv.extend({
      kind: z.string().max(64),
      details: z.record(z.string(), z.json()),
    }),
  )
  .handler(({ data: { env, ...body } }) =>
    phloApi('api/v1/host-jobs', jobSchema, {
      env,
      body,
      headers: aboutThePage(),
    }),
  )

/** Starts what does things on the computer for these pages. */
export const startHelper = createServerFn({ method: 'POST' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    phloApi('api/v1/host-helper', helperSchema, { env, body: {} }),
  )

const oneJob = inEnv.extend({ id: z.string().regex(/^[0-9a-f]{32}$/) })

/** Asks it to stop. It is over a moment later, and says then how it left things. */
export const stopHostJob = createServerFn({ method: 'POST' })
  .validator(oneJob)
  .handler(({ data: { env, id } }) =>
    phloApi(`api/v1/host-jobs/${id}/stop`, jobSchema, {
      env,
      body: {},
      headers: aboutThePage(),
    }),
  )

/** For the page of one request. Null for someone who may not see it. */
export const getHostJobPage = createServerFn({ method: 'GET' })
  .validator(inEnv.extend({ id: z.string() }))
  .handler(({ data: { env, id } }) =>
    forAdmins(
      orNotFound(
        phloApi(
          `api/v1/host-jobs/${encodeURIComponent(id)}?last=1000`,
          jobWithLinesSchema,
          { env, headers: aboutThePage() },
        ),
      ),
    ),
  )

export const getHostJob = createServerFn({ method: 'GET' })
  .validator(oneJob)
  .handler(({ data: { env, id } }) =>
    phloApi(`api/v1/host-jobs/${id}?last=1000`, jobWithLinesSchema, {
      env,
      headers: aboutThePage(),
    }),
  )
