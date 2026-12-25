/** Validates and executes access and audit API operations. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { PhloApiError, phloApi } from './client'
import { fileChangeSchema, forAdmins } from './host'

const rolePolicySchema = z.object({
  policy_id: z.string(),
  effect: z.string(),
  action: z.string(),
  resource_type: z.string(),
  resource_id_pattern: z.string(),
  principal_attribute_names: z.array(z.string()),
  resource_attribute_names: z.array(z.string()),
})
const roleViewSchema = z.object({
  name: z.string(),
  description: z.string().nullable(),
  built_in: z.boolean(),
  groups: z.array(z.string()),
  includes: z.array(z.string()),
  policies: z.array(rolePolicySchema),
})
const roleCatalogSchema = z.object({
  assignment_scope: z.literal('installation'),
  policy_status: z.enum(['available', 'unavailable']),
  changes: z.enum([
    'possible',
    'no_sign_in',
    'not_allowed',
    'second_factor',
    'not_kept',
  ]),
  /** Whether a program can get a token of its own here. */
  programs: z.boolean(),
  /** Whether a change has to say why. */
  needs_reason: z.boolean(),
  /** Whether phlo can add a page to sign in on. Without containers it cannot. */
  sign_in_page: z.boolean(),
  subjects: z.array(
    z.object({
      subject: z.string(),
      kind: z.enum(['user', 'service']),
      roles: z.array(z.string()),
    }),
  ),
  items: z.array(roleViewSchema),
})
export type AdminRolePolicy = z.infer<typeof rolePolicySchema>
export type AdminRoleView = z.infer<typeof roleViewSchema>
type AdminRoleCatalog = z.infer<typeof roleCatalogSchema>
export const checkMyPermission = createServerFn({ method: 'GET' })
  .validator(
    z.object({
      action: z.string().min(1).max(120),
      resourceType: z.string().min(1).max(120),
      resourceId: z.string().min(1).max(512),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `api/v1/admin/permissions?${new URLSearchParams({
        action: data.action,
        resource_type: data.resourceType,
        resource_id: data.resourceId,
      })}`,
      z.object({ allowed: z.boolean(), reason_code: z.string().nullable() }),
    ),
  )
const serviceAccountSchema = z.object({
  subject: z.string(),
  name: z.string(),
  roles: z.array(z.string()),
  active: z.boolean(),
  version: z.number().int().nonnegative(),
  created_at: z.string(),
})
/** What statements about access did, and what is not as someone may expect. */
export const accessChangeSchema = z.object({
  did: z.array(z.string()),
  notes: z.array(z.string()),
  files: z.array(fileChangeSchema),
})
const signatureSchema = z.object({
  signature_id: z.string(),
  signer_subject: z.string(),
  meaning: z.string(),
  action: z.string(),
  target_type: z.string(),
  target_id: z.string(),
  target_version: z.string(),
  justification: z.string().nullable(),
  signed_at: z.string(),
  authentication_assurance: z.string(),
  signature_hash: z.string(),
  consumed_at: z.string().nullable(),
})
const auditEventSchema = z.object({
  event_type: z.string(),
  surface: z.string(),
  actor_subject: z.string(),
  actor_type: z.string().nullable().optional(),
  actor_roles: z.array(z.string()).optional(),
  authentication_source: z.string().nullable().optional(),
  action: z.string(),
  resource_type: z.string().nullable().optional(),
  resource_id: z.string().nullable().optional(),
  decision: z.string().nullable().optional(),
  reason_code: z.string().nullable().optional(),
  outcome: z.string().nullable().optional(),
  attributes: z.record(z.string(), z.json()).optional(),
})
const auditRecordSchema = z.object({
  sequence_number: z.number().int().positive(),
  sealed_at: z.string(),
  previous_hash: z.string(),
  record_hash: z.string(),
  event: auditEventSchema,
})
const auditPageSchema = z.object({
  surface: z.string(),
  items: z.array(auditRecordSchema),
  next_before: z.number().int().nullable(),
  total: z.number().int().nonnegative(),
  actors: z.array(z.string()),
  actions: z.array(z.string()),
  recording: z.boolean(),
})
const verificationSchema = z.object({
  surface: z.string(),
  valid: z.boolean(),
  total_records: z.number().int().nonnegative(),
  first_invalid_sequence: z.number().int().nullable(),
  error_message: z.string().nullable(),
})

export type AdminServiceAccount = z.infer<typeof serviceAccountSchema>
export type AuditRecord = z.infer<typeof auditRecordSchema>
export type AuditSignature = z.infer<typeof signatureSchema>

const page = <T extends z.ZodType>(item: T) =>
  z.object({ items: z.array(item) })
function adminError(error: unknown): never {
  if (!(error instanceof PhloApiError)) throw error
  if (error.status === 401)
    throw new Error('You were signed out. Sign in again, then try it again.')
  // The API says which rule stood in the way, and what to do about it.
  if (error.detail) throw new Error(error.detail)
  if (error.status === 403)
    throw new Error('This needs an admin, and your role is another one.')
  if (error.status === 409)
    throw new Error(
      'Someone changed this in the meantime. Close this, look at it again, then try it again.',
    )
  throw error
}

export type AdminAccess = {
  serviceAccounts: Array<AdminServiceAccount>
  roleCatalog: AdminRoleCatalog
}

async function readAccess(): Promise<AdminAccess> {
  const roleCatalog = await phloApi('api/v1/admin/roles', roleCatalogSchema)
  if (!roleCatalog.programs) return { serviceAccounts: [], roleCatalog }
  const accounts = await phloApi(
    'api/v1/admin/service-accounts',
    page(serviceAccountSchema),
  )
  return { serviceAccounts: accounts.items, roleCatalog }
}

/** Null for someone who may not see who has access. */
export const getAdminIdentity = createServerFn({ method: 'GET' }).handler(() =>
  forAdmins(readAccess()),
)

const reasonSchema = z.string().trim().max(4000).optional()

/** Changes who may do what, with statements such as `GRANT ROLE analyst TO USER anna`. */
export const changeAccess = createServerFn({ method: 'POST' })
  .validator(z.object({ sql: z.string().min(1), reason: reasonSchema }))
  .handler(({ data }) =>
    phloApi('api/v1/admin/access', accessChangeSchema, {
      method: 'POST',
      body: { sql: data.sql, reason: data.reason || null },
    }).catch(adminError),
  )

export const createServiceAccount = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      name: z.string().trim().min(1).max(120),
      roles: z.array(z.string()).min(1),
      reason: reasonSchema,
      operationId: z.string().uuid(),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      'api/v1/admin/service-accounts',
      z.object({ account: serviceAccountSchema, token: z.string() }),
      {
        method: 'POST',
        idempotencyKey: data.operationId,
        body: {
          name: data.name,
          roles: data.roles,
          reason: data.reason || null,
        },
      },
    ).catch(adminError),
  )

export const revokeServiceAccount = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      subject: z.string().min(1),
      expectedVersion: z.number().int().positive(),
      reason: reasonSchema,
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `api/v1/admin/service-accounts/${encodeURIComponent(data.subject)}${
        data.reason ? `?${new URLSearchParams({ reason: data.reason })}` : ''
      }`,
      serviceAccountSchema,
      {
        method: 'DELETE',
        headers: { 'expected-version': String(data.expectedVersion) },
      },
    ).catch(adminError),
  )

const auditFilters = z.object({
  since: z.iso.datetime({ offset: true }).optional(),
  until: z.iso.datetime({ offset: true }).optional(),
  actor_subject: z.string().min(1).optional(),
  action: z.string().min(1).optional(),
  signed_only: z.boolean().optional(),
  before: z.number().int().positive().optional(),
})
function auditQuery(data: z.infer<typeof auditFilters>) {
  const query = new URLSearchParams({ surface: 'phlo-api' })
  for (const [key, value] of Object.entries(data)) {
    if (value !== undefined) query.set(key, String(value))
  }
  return query
}

async function readAuditLog(data: z.infer<typeof auditFilters>) {
  const query = auditQuery(data)
  query.set('limit', '500')
  const [records, verification, signatures] = await Promise.all([
    phloApi(`api/v1/admin/audit/records?${query}`, auditPageSchema),
    phloApi('api/v1/admin/audit/verify?surface=phlo-api', verificationSchema),
    phloApi('api/v1/signatures', page(signatureSchema)),
  ])
  return { ...records, verification, signatures: signatures.items }
}

/** Null for someone who may not read it. */
export const getAuditLog = createServerFn({ method: 'GET' })
  .validator(auditFilters)
  .handler(({ data }) => forAdmins(readAuditLog(data)))

export const exportAuditLog = createServerFn({ method: 'GET' })
  .validator(auditFilters)
  .handler(({ data }) => {
    const query = auditQuery(data)
    query.set('limit', '5000')
    return phloApi(`api/v1/admin/audit/export?${query}`, z.string(), {
      responseType: 'text',
    })
  })
