/** Configures authenticated server-side requests to the Phlo API. */
import { createServerOnlyFn } from '@tanstack/react-start'
import { getRequestHeader } from '@tanstack/react-start/server'
import { z } from 'zod'

export const environmentSchema = z.string().regex(/^[a-z][a-z0-9_-]{0,62}$/)
export const environmentSearchSchema = z.object({
  env: z.union([environmentSchema, z.literal('')]).default(''),
})

export const overviewSchema = z.object({
  env: environmentSchema,
  asset_count: z.number().int().nonnegative(),
  materialized_asset_count: z.number().int().nonnegative(),
  latest_materialization_at: z.string().nullable(),
  incident_counts: z.record(z.string(), z.number().int().nonnegative()),
  freshness_counts: z.object({
    fresh: z.number().int().nonnegative(),
    stale: z.number().int().nonnegative(),
    unknown: z.number().int().nonnegative(),
  }),
  run_status_counts: z.record(z.string(), z.number().int().nonnegative()),
  run_history_truncated: z.boolean(),
  quality_checks: z.object({
    status: z.enum(['available', 'unknown']),
    counts: z
      .object({
        passing: z.number().int().nonnegative(),
        total: z.number().int().nonnegative(),
        unevaluated: z.number().int().nonnegative(),
      })
      .nullable(),
    failing_assets: z.array(z.string()).nullable().optional(),
    reason: z.string().nullable(),
  }),
})

export const servicesSchema = z.object({
  env: environmentSchema,
  dagster_location: z.string().nullable().optional(),
  nessie_ref: z.string().nullable().optional(),
  items: z.array(
    z.object({
      id: z.string(),
      status: z.enum([
        'healthy',
        'degraded',
        'unhealthy',
        'unknown',
        'unavailable',
        'inactive',
      ]),
      observed_at: z.string().nullable(),
      response_time_seconds: z.number().nullable(),
      runtime_state: z
        .enum(['running', 'starting', 'stopped', 'unknown'])
        .optional(),
      definition_state: z
        .enum(['configured', 'available', 'disabled', 'unknown'])
        .optional(),
      reason: z.string().nullable().optional(),
      detail: z.string().nullable().optional(),
      health_origin: z.string().nullable().optional(),
    }),
  ),
  next_cursor: z.string().nullable(),
})

export type ObservatoryOverview = z.infer<typeof overviewSchema>
export type ObservatoryServiceList = z.infer<typeof servicesSchema>

const unlistedReasons = new Set([
  'no_environment_binding',
  'disabled',
  // A setup job that did its work and ended.
  'completed',
])

/** The services of this environment, with the ones that need someone first. */
export function environmentServices(services: ObservatoryServiceList['items']) {
  const listed = services.filter(
    (service) => !unlistedReasons.has(service.reason ?? ''),
  )
  const bad = listed.filter((service) => serviceHealthTone(service) === 'bad')
  return [...bad, ...listed.filter((service) => !bad.includes(service))]
}

const reasonLabels: Partial<Record<string, string>> = {
  no_environment_binding: 'not bound',
  probe_not_configured: 'not configured',
  health_probe_failed: 'probe failed',
  health_probe_http_error: 'probe failed',
  health_probe_deadline_exceeded: 'probe timed out',
  restarting: 'keeps restarting',
  failed: 'failed',
  starting: 'starting',
  stopped: 'stopped',
  not_watched: 'not watched',
}

export function serviceHealthTone(
  service: ObservatoryServiceList['items'][number],
  now = Date.now(),
): 'ok' | 'warn' | 'bad' | 'neutral' {
  if (
    service.status === 'unhealthy' ||
    (service.status === 'unavailable' && service.observed_at)
  )
    return 'bad'
  const observed = service.observed_at ? Date.parse(service.observed_at) : NaN
  if (!Number.isFinite(observed) || now - observed > 300_000 || observed > now)
    return 'neutral'
  if (service.status === 'healthy') return 'ok'
  if (service.status === 'degraded') return 'warn'
  return 'neutral'
}

export function serviceHealthLabel(
  service: ObservatoryServiceList['items'][number],
  now = Date.now(),
): string {
  const label = reasonLabels[service.reason ?? '']
  if (label) return label
  if (
    (service.status === 'healthy' || service.status === 'degraded') &&
    serviceHealthTone(service, now) === 'neutral'
  )
    return service.observed_at &&
      Number.isFinite(Date.parse(service.observed_at)) &&
      Date.parse(service.observed_at) <= now
      ? 'stale observation'
      : 'unknown'
  return service.status
}

const signInMessage = 'Sign in to access Phlo. Your session may have expired.'
const permissionMessage =
  'Your account does not have permission for this page or action. Contact a Phlo administrator.'

// The API writes these messages for the people who use it; other bodies are not shown.
const apiErrorSchema = z.object({
  error: z.object({
    code: z.string().regex(/^[a-z][a-z0-9_]{0,63}$/),
    message: z.string(),
  }),
})

const maximumDetailLength = 600

// SQL by its shape, in any case, so that prose such as "Select a table" is kept.
const quotedStatement =
  /\bselect\s+(?:distinct\s+)?(?:\*|["`\w.]+(?:\([^)]*\))?(?:\s*,|\s+(?:as|from)\b))|\binsert\s+into\b|\bdelete\s+from\b|\bupdate\s+\S+\s+set\b/i

/** Make an API message safe to show, or return nothing when it explains nothing. */
function safeDetail(message: string | undefined): string | undefined {
  const text = Array.from(message ?? '')
    .map((character) => {
      const point = character.codePointAt(0) ?? 0
      return point < 32 || point === 127 ? ' ' : character
    })
    .join('')
    .replace(/ {2,}/g, ' ')
    .replace(
      /\b(authorization|bearer|token|password|secret|api[_-]?key)\s*[:=]\s*(?:bearer\s+)?\S+/gi,
      '$1=[redacted]',
    )
    .replace(/:\/\/[^\s/@]+@/g, '://[redacted]@')
    // A link's query can hold a signature that opens what it points to.
    .replace(/(:\/\/[^\s?#]+)[?#]\S*/g, '$1')
    .trim()
  // A bare code such as access_denied says no more than the status does.
  if (!text.includes(' ')) return
  // A quoted statement is the server's own query, not an explanation.
  if (quotedStatement.test(text)) return
  return text.length > maximumDetailLength
    ? `${text.slice(0, maximumDetailLength - 1).trimEnd()}…`
    : text
}

function errorSummary(status: number, detail: string | undefined) {
  if (status === 401) return signInMessage
  if (status === 403)
    return detail ? `${permissionMessage} ${detail}` : permissionMessage
  return detail ?? `Phlo API request failed (${status}).`
}

export class PhloApiError extends Error {
  /** The server's own explanation, when it gave one that is safe to show. */
  readonly detail: string | undefined
  constructor(
    readonly status: number,
    detail?: string,
    readonly reasonCode?: string,
    readonly correlationId?: string,
  ) {
    const explanation = safeDetail(detail)
    super(
      [
        errorSummary(status, explanation),
        reasonCode && !explanation ? `Reason: ${reasonCode}.` : undefined,
        correlationId ? `Reference: ${correlationId}.` : undefined,
      ]
        .filter(Boolean)
        .join(' '),
    )
    this.name = 'PhloApiError'
    this.detail = explanation
  }
}

/** Optional reads may fail independently; identity and permission failures may not. */
export async function optionalRead<T>(request: Promise<T>) {
  try {
    return { state: 'available' as const, data: await request }
  } catch (error) {
    if (error instanceof PhloApiError && [401, 403].includes(error.status))
      throw error
    return {
      state: 'unavailable' as const,
      error:
        error instanceof Error ? error.message : 'Phlo API is unavailable.',
    }
  }
}

const reclamationExplanations = {
  retention_minimum_not_elapsed:
    'The configured minimum audit retention period has not elapsed. Archiving alone does not permit reclamation.',
  reclamation_requires_resolved_mutations:
    'Reclamation requires resolved mutation evidence. Reconcile durable receipts first; do not retry an unknown mutation.',
}

async function apiErrorDetail(response: Response) {
  let payload: unknown
  try {
    payload = await response.json()
  } catch {
    return
  }
  const result = apiErrorSchema.safeParse(payload)
  if (!result.success) return
  const { code, message } = result.data.error
  // An unexpected failure describes the server's insides, not what to do about it.
  if (code === 'internal_error') return { code, message: undefined }
  for (const [reason, explanation] of Object.entries(reclamationExplanations))
    if (new RegExp(`\\b${reason}\\b`).test(message))
      return { code: reason, message: explanation }
  return { code, message }
}

export async function parseApiResponse<T>({
  response,
  schema,
  env,
  responseType,
}: {
  response: Response
  schema: z.ZodType<T>
  env?: z.infer<typeof environmentSchema>
  responseType?: 'json' | 'text'
}): Promise<T> {
  if (!response.ok) {
    const id = z
      .string()
      .regex(/^[A-Za-z0-9_-]{1,64}$/)
      .safeParse(response.headers.get('x-request-id'))
    const detail = await apiErrorDetail(response)
    throw new PhloApiError(
      response.status,
      detail?.message,
      response.headers.get('x-phlo-mutation-outcome') ===
        'rejected-before-write'
        ? 'rejected_before_write'
        : detail?.code,
      id.success ? id.data : undefined,
    )
  }
  let payload: unknown
  try {
    const text = await response.text()
    payload =
      responseType === 'text'
        ? text
        : JSON.parse(
            text,
            (_key: string, value: unknown, context?: { source: string }) => {
              // Iceberg uses 64-bit snapshot IDs. Keep their exact JSON digits instead of rounding them.
              if (
                typeof value === 'number' &&
                Number.isInteger(value) &&
                !Number.isSafeInteger(value)
              ) {
                if (context?.source && /^-?\d+$/.test(context.source))
                  return context.source
                throw new Error('An integer exceeds JavaScript precision.')
              }
              return value
            },
          )
  } catch {
    throw new Error('Phlo API returned invalid JSON.')
  }
  let result: T
  try {
    result = schema.parse(payload)
  } catch {
    throw new Error('Phlo API response did not match the expected contract.')
  }
  if (
    env &&
    typeof result === 'object' &&
    result !== null &&
    'env' in result &&
    result.env !== env
  ) {
    throw new Error('Phlo API returned data for a different environment.')
  }
  return result
}

function apiRequestContent(
  body: unknown,
  rawBody: ArrayBuffer | undefined,
  method: string | undefined,
) {
  if (body !== undefined && rawBody !== undefined)
    throw new Error('Choose either JSON or binary API request content.')
  const content =
    rawBody ?? (body === undefined ? undefined : JSON.stringify(body))
  return {
    body: content,
    method: method ?? (content === undefined ? 'GET' : 'POST'),
  }
}

/** What to say when the API is up but slow. A change may still finish after we stop waiting. */
function timedOut(timeoutMs: number, method: string) {
  const waited = `Phlo API did not answer within ${Math.round(timeoutMs / 1000)} seconds.`
  return method === 'GET'
    ? `${waited} Try again.`
    : `${waited} It may still be working, so reload the page to see the result before you try again.`
}

export const phloApi = createServerOnlyFn(
  async <T>(
    path: string,
    schema: z.ZodType<T>,
    options: {
      env?: z.infer<typeof environmentSchema>
      body?: unknown
      rawBody?: ArrayBuffer
      method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
      idempotencyKey?: string
      responseType?: 'json' | 'text'
      headers?: Record<string, string>
      timeoutMs?: number
    } = {},
  ): Promise<T> => {
    const baseUrl = process.env.PHLO_API_URL
    if (!baseUrl)
      throw new Error(
        'Phlo API is not configured (set PHLO_API_URL on the server).',
      )

    const content = apiRequestContent(
      options.body,
      options.rawBody,
      options.method,
    )
    const headers = new Headers(options.headers)
    const authorization = getRequestHeader('authorization')
    const accessToken = getRequestHeader('x-auth-request-access-token')
    const bearer = authorization?.startsWith('Bearer ')
      ? authorization
      : accessToken
        ? `Bearer ${accessToken}`
        : undefined
    if (bearer) headers.set('authorization', bearer)
    if (options.body !== undefined)
      headers.set('content-type', 'application/json')
    if (options.idempotencyKey)
      headers.set('idempotency-key', options.idempotencyKey)

    const timeoutMs = options.timeoutMs ?? 10_000
    let response: Response
    try {
      response = await fetch(new URL(path, `${baseUrl.replace(/\/$/, '')}/`), {
        headers,
        ...content,
        cache: 'no-store',
        signal: AbortSignal.timeout(timeoutMs),
      })
    } catch (error) {
      if (error instanceof Error && error.name === 'TimeoutError')
        throw new Error(timedOut(timeoutMs, content.method ?? 'GET'))
      throw new Error('Phlo API is unreachable.')
    }

    return parseApiResponse({
      response,
      schema,
      env: options.env,
      responseType: options.responseType,
    })
  },
)
