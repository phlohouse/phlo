/** Validates and executes branch comparison, checking, and lifecycle operations. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { environmentSchema, phloApi } from './client'
import { runStatusSchema } from './jobs'

const refSchema = z.object({
  env: environmentSchema,
  name: z.string(),
  type: z.enum(['BRANCH', 'TAG']),
  hash: z.string(),
  protected: z.boolean(),
})
const refsSchema = z.object({
  env: environmentSchema,
  items: z.array(refSchema),
})
const wapApprovalSchema = z.object({
  state: z.enum(['awaiting', 'approved', 'rejected']),
  candidate: z.string().nullable(),
  required_by: z.array(z.string()),
  stale: z.boolean(),
  requested_at: z.iso.datetime({ offset: true }).nullable(),
  decided_by: z.string().nullable(),
  decided_at: z.iso.datetime({ offset: true }).nullable(),
  reason: z.string().nullable(),
})
const wapDecisionSchema = z.object({
  env: environmentSchema,
  logical_run_id: z.string(),
  decision: z.enum(['approved', 'rejected']),
  candidate: z.string(),
  decided_by: z.string(),
  decided_at: z.iso.datetime({ offset: true }),
  reason: z.string().nullable(),
})
export const wapPageSchema = z.object({
  env: environmentSchema,
  items: z.array(
    z.object({
      logical_run_id: z.string().min(1),
      run_id: z.string().min(1),
      job_id: z.string().min(1),
      status: runStatusSchema,
      created_at: z.iso.datetime({ offset: true }),
      staging_ref: z.string().min(1),
      tables: z.array(z.string()).default([]),
      partition: z.string().nullable().default(null),
      catalog_system: z.string().nullable(),
      strategy: z.enum(['branch', 'snapshot', 'unknown']),
      branch_state: z.enum(['present', 'absent', 'unknown', 'not_applicable']),
      branch_hash: z.string().nullable(),
      report_state: z.enum(['verified', 'missing', 'invalid']),
      lifecycle_status: z.string().nullable(),
      reported_at: z.iso.datetime({ offset: true }).nullable(),
      failure_reason: z.string().nullable().default(null),
      approval: wapApprovalSchema.nullable().default(null),
    }),
  ),
  scanned_runs: z.number().int().nonnegative(),
  scan_limit: z.number().int().positive(),
  scan_limited: z.boolean(),
  catalog_available: z.boolean(),
})
const commitSchema = z.object({
  hash: z.string(),
  parent_hashes: z.array(z.string()),
  message: z.string().nullable(),
  author: z.string().nullable(),
  committer: z.string().nullable(),
  committed_at: z.string().nullable(),
})
const commitsSchema = z.object({
  env: environmentSchema,
  branch: z.string(),
  items: z.array(commitSchema),
  next_cursor: z.string().nullable(),
})
const diffSchema = z.object({
  env: environmentSchema,
  source: z.string(),
  target: z.string(),
  source_hash: z.string(),
  target_hash: z.string(),
  items: z.array(
    z.object({
      key: z.string(),
      status: z.enum(['added', 'modified', 'deleted']),
      from_content_id: z.string().nullable(),
      to_content_id: z.string().nullable(),
    }),
  ),
  truncated: z.boolean(),
})
const compareSchema = z.object({
  env: environmentSchema,
  source: z.string(),
  target: z.string(),
  source_hash: z.string(),
  target_hash: z.string(),
  merge_base: z.string().nullable(),
  ahead: z.number().int().nonnegative().nullable(),
  behind: z.number().int().nonnegative().nullable(),
  merged: z.boolean(),
  status: z.enum(['compared', 'unavailable']),
})
const checkSchema = z.object({
  name: z.enum(['tests', 'contracts', 'audits']),
  status: z.enum(['passed', 'failed', 'unavailable']),
  run_id: z.string().nullable(),
  message: z.string().nullable(),
})
const checksSchema = z.object({
  env: environmentSchema,
  branch: z.string(),
  branch_hash: z.string(),
  items: z.array(checkSchema),
  passed: z.boolean(),
  status: z.enum(['succeeded', 'rejected']),
})
const actionSchema = z.object({
  env: environmentSchema,
  operation: z.string(),
  branch: z.string(),
  target: z.string().nullable(),
  status: z.enum(['succeeded', 'conflict', 'rejected']),
  source_hash: z.string().nullable(),
  target_hash: z.string().nullable(),
  resulting_hash: z.string().nullable(),
  details: z.record(z.string(), z.json()),
})
const signatureSchema = z.object({ signature_id: z.string() }).passthrough()

export type BranchRef = z.infer<typeof refSchema>
export type BranchCommit = z.infer<typeof commitSchema>
export type BranchDiff = z.infer<typeof diffSchema>
export type BranchComparison = z.infer<typeof compareSchema>
export type BranchCheck = z.infer<typeof checkSchema>
export type BranchAction = z.infer<typeof actionSchema>

const envInput = z.object({ env: environmentSchema })
const detailInput = envInput.extend({
  branch: z.string().min(1),
  target: z.string().min(1),
  after: z.string().min(1).optional(),
})
const mutationInput = z.object({
  env: environmentSchema,
  idempotencyKey: z.string().min(1),
  confirmed: z.literal(true),
})
const branchActionTimeoutMs = 120_000

export const getBranchesPage = createServerFn({ method: 'GET' })
  .validator(envInput)
  .handler(async ({ data: { env } }) => {
    const refs = await phloApi(`/api/v1/branches/refs?env=${env}`, refsSchema, {
      env,
    })
    return {
      env,
      branches: refs.items.filter((item) => item.type === 'BRANCH'),
      tags: refs.items.filter((item) => item.type === 'TAG'),
    }
  })

export const getWapRuns = createServerFn({ method: 'GET' })
  .validator(envInput)
  .handler(({ data: { env } }) =>
    phloApi(`/api/v1/wap/runs?env=${env}`, wapPageSchema, { env }),
  )

export const decideWapApproval = createServerFn({ method: 'POST' })
  .validator(
    mutationInput.extend({
      logicalRunId: z.string().min(1),
      decision: z.enum(['approved', 'rejected']),
      candidate: z.string().min(1),
      reason: z.string().max(2000).optional(),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `/api/v1/wap/runs/${encodeURIComponent(data.logicalRunId)}/approval?env=${data.env}`,
      wapDecisionSchema,
      {
        env: data.env,
        method: 'POST',
        idempotencyKey: data.idempotencyKey,
        body: {
          decision: data.decision,
          candidate: data.candidate,
          reason: data.reason || null,
        },
      },
    ),
  )

export const getBranchDetail = createServerFn({ method: 'GET' })
  .validator(detailInput)
  .handler(async ({ data }) => {
    const branch = encodeURIComponent(data.branch),
      target = encodeURIComponent(data.target),
      query = `env=${data.env}&target=${target}`
    const [ref, commits, diff, comparison] = await Promise.all([
      phloApi(`/api/v1/branches/${branch}?env=${data.env}`, refSchema, {
        env: data.env,
      }),
      phloApi(
        `/api/v1/branches/${branch}/commits?env=${data.env}&limit=100${data.after ? `&after=${encodeURIComponent(data.after)}` : ''}`,
        commitsSchema,
        { env: data.env },
      ),
      phloApi(`/api/v1/branches/${branch}/diff?${query}`, diffSchema, {
        env: data.env,
      }),
      phloApi(`/api/v1/branches/${branch}/compare?${query}`, compareSchema, {
        env: data.env,
      }),
    ])
    return { ref, commits, diff, comparison }
  })

export const createBranch = createServerFn({ method: 'POST' })
  .validator(
    mutationInput.extend({
      name: z.string().min(1),
      fromRef: z.string().min(1),
    }),
  )
  .handler(({ data }) =>
    phloApi(`/api/v1/branches?env=${data.env}`, actionSchema, {
      env: data.env,
      method: 'POST',
      idempotencyKey: data.idempotencyKey,
      body: { name: data.name, from_ref: data.fromRef },
    }),
  )

export const deleteBranch = createServerFn({ method: 'POST' })
  .validator(
    mutationInput.extend({
      branch: z.string().min(1),
      expectedHash: z.string().min(1),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `/api/v1/branches/${encodeURIComponent(data.branch)}?env=${data.env}`,
      actionSchema,
      {
        env: data.env,
        method: 'DELETE',
        idempotencyKey: data.idempotencyKey,
        body: { expected_hash: data.expectedHash },
      },
    ),
  )

export const runBranchChecks = createServerFn({ method: 'POST' })
  .validator(
    mutationInput.extend({
      branch: z.string().min(1),
      expectedHash: z.string().min(1),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `/api/v1/branches/${encodeURIComponent(data.branch)}/checks?env=${data.env}`,
      checksSchema,
      {
        env: data.env,
        method: 'POST',
        idempotencyKey: data.idempotencyKey,
        timeoutMs: branchActionTimeoutMs,
        body: { expected_hash: data.expectedHash },
      },
    ),
  )

export const rebaseBranch = createServerFn({ method: 'POST' })
  .validator(
    mutationInput.extend({
      branch: z.string().min(1),
      target: z.string().min(1),
      sourceHash: z.string().min(1),
      targetHash: z.string().min(1),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `/api/v1/branches/${encodeURIComponent(data.branch)}/rebase?env=${data.env}`,
      actionSchema,
      {
        env: data.env,
        method: 'POST',
        idempotencyKey: data.idempotencyKey,
        timeoutMs: branchActionTimeoutMs,
        body: {
          target: data.target,
          expected_source_hash: data.sourceHash,
          expected_target_hash: data.targetHash,
        },
      },
    ),
  )

const mergeInput = mutationInput.extend({
  branch: z.string().min(1),
  target: z.string().min(1),
  sourceHash: z.string().min(1),
  targetHash: z.string().min(1),
  message: z.string().min(1).max(1000),
})
export const trialMerge = createServerFn({ method: 'POST' })
  .validator(mergeInput)
  .handler(({ data }) =>
    phloApi(
      `/api/v1/branches/${encodeURIComponent(data.branch)}/trial-merge?env=${data.env}`,
      actionSchema,
      {
        env: data.env,
        method: 'POST',
        idempotencyKey: data.idempotencyKey,
        timeoutMs: branchActionTimeoutMs,
        body: {
          target: data.target,
          expected_source_hash: data.sourceHash,
          expected_target_hash: data.targetHash,
          message: data.message,
        },
      },
    ),
  )

export const signAndMerge = createServerFn({ method: 'POST' })
  .validator(
    mergeInput.extend({
      signatureTargetVersion: z.string().min(1),
      signatureKey: z.string().min(1),
      mergeKey: z.string().min(1),
    }),
  )
  .handler(async ({ data }) => {
    const signature = await phloApi('/api/v1/signatures', signatureSchema, {
      method: 'POST',
      idempotencyKey: data.signatureKey,
      body: {
        action: 'branch.merge',
        target_type: 'branch',
        target_id: `${data.env}:${data.branch}->${data.target}`,
        target_version: data.signatureTargetVersion,
        meaning: 'approved',
        justification: data.message,
      },
    })
    return phloApi(
      `/api/v1/branches/${encodeURIComponent(data.branch)}/merge?env=${data.env}`,
      actionSchema,
      {
        env: data.env,
        method: 'POST',
        idempotencyKey: data.mergeKey,
        timeoutMs: branchActionTimeoutMs,
        body: {
          target: data.target,
          expected_source_hash: data.sourceHash,
          expected_target_hash: data.targetHash,
          message: data.message,
          signature_id: signature.signature_id,
        },
      },
    )
  })

const schemaField = z.object({
  field_id: z.number().int(),
  name: z.string(),
  type: z.string(),
  required: z.boolean(),
  doc: z.string().nullable(),
})
const branchSchemaSchema = z.object({
  env: environmentSchema,
  source: z.string(),
  target: z.string(),
  source_hash: z.string(),
  target_hash: z.string(),
  table_key: z.string(),
  /** Only then can a merge take chosen columns. */
  same_rows: z.boolean(),
  columns: z.array(
    z.object({
      name: z.string(),
      source: schemaField.nullable(),
      target: schemaField.nullable(),
    }),
  ),
})
export type BranchSchemaComparison = z.infer<typeof branchSchemaSchema>

export const getBranchSchemaDiff = createServerFn({ method: 'GET' })
  .validator(
    detailInput.omit({ after: true }).extend({
      tableKey: z.string().min(1).max(512),
      sourceHash: z.string().min(1),
      targetHash: z.string().min(1),
    }),
  )
  .handler(({ data }) => {
    const query = new URLSearchParams({
      env: data.env,
      target: data.target,
      table_key: data.tableKey,
      source_hash: data.sourceHash,
      target_hash: data.targetHash,
    })
    return phloApi(
      `/api/v1/branches/${encodeURIComponent(data.branch)}/schema-diff?${query}`,
      branchSchemaSchema,
      { env: data.env },
    )
  })

const side = z.enum(['source', 'target'])
/** Whose columns a merge takes for one table, by the name of the column. */
export type ColumnSides = Record<string, z.infer<typeof side>>

/** Decides it for exactly these versions of the two branches. A later decision takes its place. */
export const decideColumns = createServerFn({ method: 'POST' })
  .validator(
    mutationInput.extend({
      branch: z.string().min(1),
      target: z.string().min(1),
      sourceHash: z.string().min(1),
      targetHash: z.string().min(1),
      tableKey: z.string().min(1).max(512),
      columns: z.record(z.string(), side),
      reason: z.string().min(1).max(4000),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `/api/v1/branches/${encodeURIComponent(data.branch)}/merge-decisions?env=${data.env}`,
      z.object({ id: z.string() }),
      {
        env: data.env,
        method: 'POST',
        idempotencyKey: data.idempotencyKey,
        body: {
          target: data.target,
          source_hash: data.sourceHash,
          target_hash: data.targetHash,
          table_key: data.tableKey,
          columns: data.columns,
          justification: data.reason,
        },
      },
    ),
  )
