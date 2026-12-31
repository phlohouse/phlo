/** Flo: the project's language model, what people asked it, and the words they saved. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { aboutThePage, environmentSchema, phloApi, query } from './client'
import { forAdmins, lookSchema } from './host'

const count = z.number().int().nonnegative()
const inEnv = z.object({ env: environmentSchema })
const one = inEnv.extend({ id: z.string().min(1).max(64) })

const lastTrySchema = z
  .object({ at: z.string(), works: z.boolean(), why: z.string().nullable() })
  .nullable()

const stateSchema = z.object({
  env: environmentSchema,
  enabled: z.boolean(),
  ready: z.boolean(),
  why: z.string().nullable(),
  /** The model that writes SQL and drafts. */
  model: z.string(),
  /** Who answers in the chat, or null when the project has nobody for that. */
  chat: z
    .object({
      ready: z.boolean(),
      why: z.string().nullable(),
      model: z.string().nullable(),
      where: z.string().nullable(),
      last: lastTrySchema,
    })
    .nullable(),
  where: z.string().nullable(),
  stays_here: z.boolean(),
  shows_rows: z.boolean(),
  shows_errors: z.boolean(),
  shows_logs: z.boolean(),
  shows_files: z.boolean(),
  searches_web: z.boolean(),
  used: z.object({ tokens: count, limit: count, asks: count, people: count }),
  answer_seconds: z.number().nullable(),
  last: lastTrySchema,
})

const askSchema = z.object({
  id: z.string(),
  kind: z.string(),
  chat: z.string().nullable(),
  text: z.string().nullable(),
  /** It went on after something that it offered was done, which `text` names. */
  goes_on: z.boolean(),
  /** The person approved all that it did, before it did it. */
  approve_all: z.boolean(),
  asked_at: z.string(),
  finished_at: z.string().nullable(),
  /** `cut_off`: phlo started again before the end, and the chat goes on from there. */
  state: z.enum(['working', 'done', 'failed', 'stopped', 'cut_off']),
  doing: z.string().nullable(),
  said: z.string(),
  result: z.record(z.string(), z.json()).nullable(),
  why: z.string().nullable(),
  model: z.string(),
  shown: z.array(z.string()),
})

const suggestionKindSchema = z.enum([
  'models',
  'metrics',
  'descriptions',
  'semantic_descriptions',
])
const suggestionsSchema = askSchema.extend({
  asset_id: z.string().nullable(),
  /** What someone decided about. All the others are still open. */
  settled: z.array(
    z.object({
      item: z.string(),
      /** The change that it became, or null when nobody wants it. */
      change: z.string().nullable(),
      live: z.boolean(),
    }),
  ),
})

const recordedSchema = askSchema.extend({
  person: z.string(),
  role: z.string().nullable(),
  provider: z.string(),
  read: count,
  wrote: count,
  sent: z.array(
    z.object({
      model: z.string(),
      task: z.string(),
      turns: z.array(
        z.object({
          who: z.string(),
          text: z.string(),
          calls: z
            .array(
              z.object({
                name: z.string(),
                given: z.record(z.string(), z.json()),
              }),
            )
            .optional(),
        }),
      ),
    }),
  ),
})

const text = z.string().max(8000)
const sql = z.string().max(100_000)
const name = z.string().min(1).max(512)
const aboutSchema = z.object({
  table: name.optional(),
  run: name.optional(),
  problem: name.optional(),
  sql: sql.optional(),
  /** Every page that is open. The one that someone works in comes first. */
  open: z.array(z.string().max(1000)).max(50).optional(),
})
const newAskSchema = z.object({
  kind: z.enum([
    'descriptions',
    'semantic_descriptions',
    'sql',
    'fix',
    'models',
    'metrics',
    'explain',
    'look_into',
    'write_issue',
    'write_solution',
    'add_to_report',
    'chat',
  ]),
  text: text.optional(),
  sql: sql.optional(),
  error: text.optional(),
  asset_id: name.optional(),
  columns: z.array(name).max(2000).optional(),
  table: z.boolean().optional(),
  run_id: name.optional(),
  problem_id: name.optional(),
  chat: z.string().max(64).optional(),
  about: aboutSchema.optional(),
  after: z.object({ ask: z.string().max(64), number: count }).optional(),
  /** The answer that a restart cut off, to go on from how far it got. */
  after_restart: z.string().max(64).optional(),
  approve_all: z.boolean().optional(),
  /** Sent again with the same id, it is still the same question. */
  id: z
    .string()
    .regex(/^[0-9a-f]{32}$/)
    .optional(),
})

export type RecordedAsk = z.infer<typeof recordedSchema>
export type AssistantState = z.infer<typeof stateSchema>
export type Ask = z.infer<typeof askSchema>
export type Suggestions = z.infer<typeof suggestionsSchema>
export type Settled = Suggestions['settled'][number]
export type SuggestionKind = z.infer<typeof suggestionKindSchema>
export type NewAsk = z.infer<typeof newAskSchema>
export type AskAbout = z.infer<typeof aboutSchema>

const problem = z.string().nullable()
/** SQL that was written or repaired. Its problem is what the engine still says. */
export const writtenSqlSchema = z.object({
  sql: z.string(),
  note: z.string(),
  problem,
  tables: z.array(z.string()),
})
const draftSchema = z.object({ text: z.string(), unsure: z.string() })
export const draftedColumnsSchema = z.object({
  description: draftSchema.nullable(),
  columns: z.array(draftSchema.extend({ name: z.string() })),
})
export const semanticPartSchema = z.enum([
  'model',
  'entity',
  'dimension',
  'measure',
  'metric',
])
export const draftedMetricWordsSchema = z.object({
  items: z.array(
    draftSchema.extend({
      part: semanticPartSchema,
      model: z.string().nullable(),
      name: z.string(),
    }),
  ),
})
export const modelIdeasSchema = z.object({
  items: z.array(
    z.object({
      name: z.string(),
      why: z.string(),
      times: count,
      people: count,
      sql: z.string(),
      problem,
      columns: z.array(z.object({ name: z.string(), text: z.string() })),
      checks: z.array(z.string()),
      built_from: z.array(z.string()),
    }),
  ),
  asked: count,
  days: count,
})
const definition = z.record(z.string(), z.json())
export const metricIdeasSchema = z.object({
  items: z.array(
    z.object({
      name: z.string(),
      label: z.string(),
      description: z.string(),
      how: z.string(),
      measure: definition.nullable(),
      metric: definition,
      needs: z.array(z.string()),
      problem,
    }),
  ),
  splits: z.array(
    z.object({
      name: z.string(),
      description: z.string(),
      dimension: definition,
    }),
  ),
})
export const explainedSchema = z.object({
  cause: z.string(),
  fix: z.string(),
  fixes: z.array(
    z.object({ model: z.string(), path: z.string(), sql: z.string() }),
  ),
})
/** The text of an issue about a problem, and what a problem was. */
export const issueTextSchema = z.object({ title: z.string(), text: z.string() })
export const solutionSchema = z.object({ text: z.string() })
const wordsSchema = z.object({
  text: z.string(),
  /** What the model was not sure of, or nothing. */
  unsure: z.string(),
  before: z.string().nullable(),
})
const putLive = {
  why: z.string(),
  /** Someone said no to it. */
  dismissed: z.boolean(),
  /** The change that it was kept as, and the computer's job that puts it live. */
  change: z.string().nullable(),
  job: z.string().nullable(),
}
const offerSchema = z.discriminatedUnion('kind', [
  z.object({
    kind: z.literal('request'),
    title: z.string(),
    why: z.string(),
    /** What it asks for, which is kept with all that agents ask for. An answer that was
     * stopped before its end has none for what it did not come to. */
    request: z.string().nullable(),
  }),
  z.object({
    kind: z.literal('web'),
    /** What it wants to look up. It saw data, so a person reads this first. */
    question: z.string(),
    done: z.boolean(),
    dismissed: z.boolean(),
  }),
  z.object({
    ...putLive,
    kind: z.literal('descriptions'),
    tables: z.array(
      z.object({
        asset_id: z.string(),
        table: z.string(),
        description: wordsSchema.nullable(),
        columns: z.array(wordsSchema.extend({ name: z.string() })),
      }),
    ),
  }),
  z.object({
    ...putLive,
    kind: z.literal('models'),
    files: z.array(
      z.object({
        path: z.string(),
        before: z.string().nullable(),
        content: z.string(),
        added: count,
        removed: count,
      }),
    ),
  }),
])
export type Offer = z.infer<typeof offerSchema>
const pageSchema = z.object({
  page: z.enum([
    'home',
    'requests',
    'tables',
    'sources',
    'data_products',
    'metrics',
    'reports',
    'map',
    'connect',
    'query',
    'notebooks',
    'models',
    'changes',
    'branches',
    'terminal',
    'runs',
    'checked_first',
    'jobs',
    'logs',
    'services',
    'system_health',
    'tools',
    'upgrades',
    'backups',
    'storage',
    'people',
    'personal_data',
    'passwords',
    'audit_log',
    'settings',
  ]),
  /** The one thing to open there, such as a table. */
  of: z.string().nullable(),
  title: z.string(),
  /** It opens by itself, because someone asked to be taken there. */
  now: z.boolean(),
  /** It opens next to the page that someone is on, and does not take its place. */
  beside: z.boolean().default(false),
  /** The tab and the filters that it opens with. */
  show: z.record(z.string(), z.string()).default({}),
})
export type ShownPage = z.infer<typeof pageSchema>
export type DescribedTable = Extract<
  Offer,
  { kind: 'descriptions' }
>['tables'][number]
/** What someone made of one draft. An empty text leaves it out. */
const ownWordsSchema = z.object({
  asset_id: z.string(),
  column: z.string().nullable(),
  text: z.string(),
})
export type OwnWords = z.infer<typeof ownWordsSchema>
export const chatPartsSchema = z.object({
  steps: z
    .array(
      z.object({
        kind: z.enum([
          'search',
          'table',
          'lineage',
          'metrics',
          'run',
          'query',
          'file',
          'web',
          'offer',
          'said',
        ]),
        text: z.string(),
      }),
    )
    .default([]),
  queries: z.array(z.object({ sql: z.string(), problem })).default([]),
  // An older answer can hold offers that phlo no longer makes.
  offers: z.array(offerSchema).default([]).catch([]),
  pages: z.array(pageSchema).default([]),
  /** The pages on the web that it read. */
  sources: z
    .array(
      z.object({ address: z.url({ protocol: /^https?$/ }), title: z.string() }),
    )
    .default([])
    .catch([]),
  tables: z
    .array(z.object({ name: z.string(), asset_id: z.string() }))
    .default([]),
})
export type ChatParts = z.infer<typeof chatPartsSchema>

const answererSchema = z
  .object({ provider: z.string(), model: z.string(), where: z.string() })
  .nullable()
const bytes = count
const modelHereSchema = z.object({
  name: z.string(),
  title: z.string(),
  about: z.string(),
  download_bytes: bytes,
  memory_bytes: bytes,
  /** It is on the computer already. */
  here: z.boolean(),
})
const companySchema = z.object({
  name: z.string(),
  title: z.string(),
  key_page: z.string(),
  suggests: z.string(),
  has_key: z.boolean(),
})
const choicesSchema = z.object({
  enabled: z.boolean(),
  writer: answererSchema,
  chat: answererSchema,
  /** What it takes to run a model here, or null when nothing installed can. */
  here: z
    .object({
      title: z.string(),
      running: z.boolean(),
      program_bytes: bytes,
      in_container: z.boolean(),
      suggests: z.string(),
      models: z.array(modelHereSchema),
      memory_bytes: bytes.nullable(),
      free_bytes: bytes.nullable(),
    })
    .nullable(),
  companies: z.array(companySchema),
})
export type AssistantChoices = z.infer<typeof choicesSchema>
export type ModelsHere = NonNullable<AssistantChoices['here']>
export type Company = z.infer<typeof companySchema>
/** What a company said of a key: the models that it opens. */
export const companyModelsSchema = z.object({
  models: z.array(z.string()),
  suggests: z.string(),
})

/** Who can answer, as the lakehouse's computer sees it. Null for someone who may not choose. */
export const getAssistantChoices = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    forAdmins(
      phloApi('api/v1/host-looks/assistant.look', lookSchema(choicesSchema), {
        env,
      }),
    ),
  )

export const getAssistant = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    phloApi(`api/v1/assistant?${query({ env })}`, stateSchema, { env }),
  )

/** It answers at once, with a question that is still being worked on. */
export const askAssistant = createServerFn({ method: 'POST' })
  .validator(inEnv.extend({ ask: newAskSchema }))
  .handler(({ data: { env, ask } }) =>
    phloApi(`api/v1/assistant/asks?${query({ env })}`, askSchema, {
      env,
      body: ask,
      // What it may offer depends on where the page is open.
      headers: aboutThePage(),
      timeoutMs: 30_000,
    }),
  )

export const getAsk = createServerFn({ method: 'GET' })
  .validator(one)
  .handler(({ data: { env, id } }) =>
    phloApi(
      `api/v1/assistant/asks/${encodeURIComponent(id)}?${query({ env })}`,
      askSchema,
      { env },
    ),
  )

export const stopAsk = createServerFn({ method: 'POST' })
  .validator(one)
  .handler(({ data: { env, id } }) =>
    phloApi(
      `api/v1/assistant/asks/${encodeURIComponent(id)}?${query({ env })}`,
      askSchema,
      { env, method: 'DELETE' },
    ),
  )

/** What was suggested to you before, the newest first, with what became of it. */
export const getSuggestions = createServerFn({ method: 'GET' })
  .validator(
    inEnv.extend({ kind: suggestionKindSchema, asset_id: name.optional() }),
  )
  .handler(({ data }) =>
    phloApi(
      `api/v1/assistant/suggestions?${query(data)}`,
      z.object({ items: z.array(suggestionsSchema) }),
      { env: data.env },
    ),
  )

/** Says which change some suggestions became, or that you do not want them. */
export const settleSuggestions = createServerFn({ method: 'POST' })
  .validator(
    one.extend({
      items: z.array(z.string().max(2000)).min(1).max(5000),
      change: z.string().max(200).nullable(),
    }),
  )
  .handler(({ data: { env, id, items, change } }) =>
    phloApi(
      `api/v1/assistant/asks/${encodeURIComponent(id)}/settle?${query({ env })}`,
      z.string(),
      // The API answers with nothing once it is written down.
      { env, body: { items, change }, responseType: 'text' },
    ),
  )

const offerOf = one.extend({ number: count })

/** Does one thing that an answer offered, as it was shown. */
export const doOffer = createServerFn({ method: 'POST' })
  .validator(
    offerOf.extend({ keep: z.boolean(), words: z.array(ownWordsSchema) }),
  )
  .handler(({ data: { env, id, number, keep, words } }) =>
    phloApi(
      `api/v1/assistant/asks/${encodeURIComponent(id)}/offers/${number}/do?${query({ env })}`,
      askSchema,
      {
        env,
        body: { keep, words },
        headers: aboutThePage(),
        timeoutMs: 30_000,
      },
    ),
  )

/** Says no to one thing that an answer offered. */
export const dismissOffer = createServerFn({ method: 'POST' })
  .validator(offerOf)
  .handler(({ data: { env, id, number } }) =>
    phloApi(
      `api/v1/assistant/asks/${encodeURIComponent(id)}/offers/${number}/dismiss?${query({ env })}`,
      askSchema,
      {
        env,
        body: {},
        headers: aboutThePage(),
        timeoutMs: 30_000,
      },
    ),
  )

/** Which of the two models: the one that writes, or the one of the chat. */
const ofOne = inEnv.extend({ chat: z.boolean() })

/** Asks the model one short question, also while it is turned off for everybody else. */
export const testAssistant = createServerFn({ method: 'POST' })
  .validator(ofOne)
  .handler(({ data: { env, chat } }) =>
    phloApi(`api/v1/assistant/test?${query({ env })}`, askSchema, {
      env,
      body: { chat },
      timeoutMs: 30_000,
    }),
  )

/** The models that the provider says it has, for people who may change the settings. */
export const getModelNames = createServerFn({ method: 'GET' })
  .validator(ofOne)
  .handler(({ data: { env, chat } }) =>
    phloApi(
      `api/v1/assistant/models?${query({ env, chat: String(chat) })}`,
      z.object({ items: z.array(z.string()), why: z.string().nullable() }),
      { env, timeoutMs: 30_000 },
    ),
  )

/** Everything that went out lately. Null for someone who is no admin. */
export const getAsked = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    forAdmins(
      phloApi(
        `api/v1/assistant/record?${query({ env, limit: 200 })}`,
        z.object({ env: environmentSchema, items: z.array(recordedSchema) }),
        { env },
      ),
    ),
  )

export const getChats = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    phloApi(
      `api/v1/assistant/chats?${query({ env })}`,
      z.object({
        items: z.array(
          z.object({ id: z.string(), title: z.string(), last_at: z.string() }),
        ),
      }),
      { env },
    ),
  )

export const getChat = createServerFn({ method: 'GET' })
  .validator(one)
  .handler(({ data: { env, id } }) =>
    phloApi(
      `api/v1/assistant/chats/${encodeURIComponent(id)}?${query({ env })}`,
      z.object({ id: z.string(), items: z.array(askSchema) }),
      { env },
    ),
  )

export const deleteChat = createServerFn({ method: 'POST' })
  .validator(one)
  .handler(({ data: { env, id } }) =>
    phloApi(
      `api/v1/assistant/chats/${encodeURIComponent(id)}?${query({ env })}`,
      z.string(),
      {
        env, // The API answers with nothing once it is gone.
        method: 'DELETE',
        responseType: 'text',
      },
    ),
  )

export const savedWordsSchema = z.object({
  change: z.string(),
  state: z.enum(['live', 'waits_for_review', 'waits_for_someone']),
})
export type SavedWords = z.infer<typeof savedWordsSchema>
const words = z.string().max(2000)

/** Says what a table and its columns are, who owns it and which domain it is in. An empty text takes the old one away. */
export const saveDescriptions = createServerFn({ method: 'POST' })
  .validator(
    inEnv.extend({
      asset_id: name,
      description: words.optional(),
      owner: z.string().max(160).optional(),
      domain: z.string().max(60).optional(),
      freshness_hours: z.number().int().min(0).max(87_600).optional(),
      columns: z.record(z.string(), words).optional(),
    }),
  )
  .handler(({ data: { env, ...body } }) =>
    phloApi(`api/v1/descriptions?${query({ env })}`, savedWordsSchema, {
      env,
      body,
      timeoutMs: 120_000,
    }),
  )

/** Turns tables, or everything that a job updates, off or on again. */
export const saveTurnedOff = createServerFn({ method: 'POST' })
  .validator(
    inEnv.extend({
      asset_ids: z.array(name).max(500).optional(),
      job_id: name.optional(),
      turned_off: z.boolean(),
    }),
  )
  .handler(({ data: { env, ...body } }) =>
    phloApi(`api/v1/turned-off?${query({ env })}`, savedWordsSchema, {
      env,
      body,
      timeoutMs: 120_000,
    }),
  )

export const saveMetricDescriptions = createServerFn({ method: 'POST' })
  .validator(
    inEnv.extend({
      items: z
        .array(
          z.object({
            part: semanticPartSchema,
            name,
            model: z.string().optional(),
            description: words,
          }),
        )
        .min(1),
    }),
  )
  .handler(({ data: { env, items } }) =>
    phloApi(
      `api/v1/semantic/descriptions?${query({ env })}`,
      savedWordsSchema,
      {
        env,
        body: { items },
        timeoutMs: 120_000,
      },
    ),
  )

/** Keeps new metrics for a table as a change, and gives its id. */
export const addMetrics = createServerFn({ method: 'POST' })
  .validator(
    inEnv.extend({
      asset_id: name,
      dimensions: z.array(definition),
      measures: z.array(definition),
      metrics: z.array(definition),
    }),
  )
  .handler(({ data: { env, ...body } }) =>
    phloApi(
      `api/v1/semantic/metrics?${query({ env })}`,
      z.object({ id: z.string() }),
      { env, body, timeoutMs: 60_000 },
    ),
  )
