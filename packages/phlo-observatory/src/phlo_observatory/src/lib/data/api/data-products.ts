/** The data products: named groups of tables, and tables that the code declares. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { environmentSchema, orNotFound, phloApi } from './client'
import { readAllTables } from './tables'

const canonicalSchema = z
  .object({
    product_id: z.string(),
    table_id: z.string(),
    declared: z.boolean(),
    owner: z.string().nullable(),
    classifications: z.array(z.string()),
    publication_state: z.string().nullable(),
    readiness: z
      .object({
        ready: z.boolean(),
        action: z.string(),
        reasons: z.array(z.string()),
      })
      .catchall(z.json()),
  })
  .catchall(z.json())
const declaredSchema = canonicalSchema.extend({
  asset_id: z.string().nullable(),
  domain: z.string().nullish(),
  review_state: z.string().nullable(),
  approval_state: z.string().nullable(),
})
export type DeclaredProduct = z.infer<typeof declaredSchema>
const productSchema = z.object({
  product_id: z.string(),
  env: environmentSchema,
  name: z.string(),
  purpose: z.string(),
  owner: z.string(),
  classifications: z.array(z.string()),
  member_table_ids: z.array(z.string()),
  version: z.number().int().positive(),
  status: z.enum(['draft', 'archived']),
  created_at: z.string(),
  updated_at: z.string(),
  domain: z.string().nullish(),
  members: z.array(
    z.object({
      table_id: z.string(),
      canonical: canonicalSchema.nullable(),
      reason: z.string().nullable(),
    }),
  ),
  sharing_status: z.literal('unavailable'),
  sharing_reason: z.string(),
})
export type DataProduct = z.infer<typeof productSchema>

/** How many of its tables are published. phlo publishes tables, one at a time. */
export const publishedTables = ({ members }: Pick<DataProduct, 'members'>) =>
  members.filter(
    ({ canonical }) => canonical?.publication_state === 'published',
  ).length

/** A data product is published once every one of its tables is. */
export const groupState = (product: Pick<DataProduct, 'members' | 'status'>) =>
  product.status === 'archived'
    ? 'Archived'
    : product.members.length &&
        publishedTables(product) === product.members.length
      ? 'Published'
      : 'Draft'
export const productInputSchema = z
  .object({
    env: environmentSchema,
    product_id: z.string().regex(/^[a-z][a-z0-9_-]{0,62}$/),
    name: z.string().trim().min(1).max(160),
    purpose: z.string().trim().min(1).max(4000),
    owner: z.string().trim().min(1).max(160),
    classifications: z.array(z.string().trim().min(1).max(160)).min(1).max(10),
    member_table_ids: z
      .array(z.string().min(1))
      .min(1)
      .max(50)
      .refine(
        (items) => new Set(items).size === items.length,
        'Choose each table once.',
      ),
  })
  .strict()
export const getDataProducts = createServerFn({ method: 'GET' })
  .validator(
    z.object({
      env: environmentSchema,
      include_archived: z.boolean().optional(),
    }),
  )
  .handler(async ({ data: { env, include_archived } }) => {
    const [products, declared, tables] = await Promise.all([
      phloApi(
        `api/v1/data-products?env=${encodeURIComponent(env)}${include_archived ? '&include_archived=true' : ''}`,
        z.object({ env: environmentSchema, items: z.array(productSchema) }),
        { env },
      ),
      phloApi(
        `api/v1/data-products/declared?env=${encodeURIComponent(env)}`,
        z.object({
          env: environmentSchema,
          items: z.array(declaredSchema),
          truncated: z.boolean(),
        }),
        { env },
      ),
      readAllTables(env),
    ])
    return { ...products, declared, tables }
  })
export const getDataProduct = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, product_id: z.string() }))
  .handler(async ({ data }) => {
    const [product, tables] = await Promise.all([
      orNotFound(
        phloApi(
          `api/v1/data-products/${encodeURIComponent(data.product_id)}?env=${encodeURIComponent(data.env)}`,
          productSchema,
          { env: data.env },
        ),
      ),
      readAllTables(data.env),
    ])
    return { product, tables }
  })
export const createDataProduct = createServerFn({ method: 'POST' })
  .validator(productInputSchema)
  .handler(({ data: { env, ...data } }) =>
    phloApi(
      `api/v1/data-products?env=${encodeURIComponent(env)}`,
      productSchema,
      { env, method: 'POST', body: { ...data, expected_version: 0 } },
    ),
  )
export const updateDataProduct = createServerFn({ method: 'POST' })
  .validator(
    productInputSchema.extend({
      expected_version: z.number().int().positive(),
    }),
  )
  .handler(({ data: { env, ...data } }) =>
    phloApi(
      `api/v1/data-products/${encodeURIComponent(data.product_id)}?env=${encodeURIComponent(env)}`,
      productSchema,
      { env, method: 'PUT', body: data },
    ),
  )

export const changeProductLifecycle = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      env: environmentSchema,
      id: z.string().min(1),
      action: z.enum(['archive', 'restore']),
      expected_version: z.number().int().positive(),
    }),
  )
  .handler(({ data: { env, id, action, expected_version } }) =>
    phloApi(
      `api/v1/data-products/${encodeURIComponent(id)}/${action === 'archive' ? 'archive' : 'restore'}?env=${env}`,
      productSchema,
      { env, method: 'POST', body: { expected_version } },
    ),
  )

const publishingState = z.enum(['published', 'ready', 'review', 'blocked'])
const publishingSchema = z.object({
  env: environmentSchema,
  product_id: z.string(),
  state: publishingState,
  review_required: z.boolean(),
  tables: z.array(
    z.object({
      table_id: z.string(),
      state: publishingState,
      has: z.array(z.string()),
      lacks: z.array(z.string()),
    }),
  ),
})
export type Publishing = z.infer<typeof publishingSchema>
const publishedSchema = z.object({
  env: environmentSchema,
  id: z.string().min(1),
  /** The one table that the project's code declares, not a group of tables. */
  declared: z.boolean(),
})
/** What each table has and lacks before the data product can be published. */
export const getPublishing = createServerFn({ method: 'GET' })
  .validator(publishedSchema)
  .handler(({ data }) =>
    phloApi(
      `api/v1/data-products/${encodeURIComponent(data.id)}/publishing?env=${encodeURIComponent(data.env)}${data.declared ? '&declared=true' : ''}`,
      publishingSchema,
      {
        env: data.env,
      },
    ),
  )
export const publishDataProduct = createServerFn({ method: 'POST' })
  .validator(
    publishedSchema.extend({
      expected_version: z.number().int().positive().nullable(),
    }),
  )
  .handler(({ data: { expected_version, ...data } }) =>
    phloApi(
      `api/v1/data-products/${encodeURIComponent(data.id)}/publish?env=${encodeURIComponent(data.env)}${data.declared ? '&declared=true' : ''}`,
      publishingSchema,
      {
        env: data.env,
        method: 'POST',
        body: { expected_version },
      },
    ),
  )

export const reclaimProductDraft = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      env: environmentSchema,
      id: z.string().min(1),
      expected_version: z.number().int().positive(),
      confirmed: z.literal(true),
      reason: z.string().trim().min(1).max(1000),
    }),
  )
  .handler(({ data: { env, id, ...body } }) =>
    phloApi(
      `api/v1/data-products/${encodeURIComponent(id)}/reclaim?env=${env}`,
      z.object({
        env: environmentSchema,
        product_id: z.string(),
        version: z.number().int().positive(),
        status: z.literal('reclaimed'),
        definition_sha256: z.string().regex(/^[a-f0-9]{64}$/),
        created_at: z.string(),
        reclaimed_at: z.string(),
        reclaimed_by: z.string(),
        reason: z.string(),
      }),
      { env, method: 'POST', body },
    ),
  )

export const exportProductDraft = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, id: z.string().min(1) }))
  .handler(({ data: { env, id } }) =>
    phloApi(
      `api/v1/data-products/${encodeURIComponent(id)}/export?env=${env}`,
      z.object({
        format: z.literal('phlo.product-draft'),
        schema_version: z.literal(1),
        env: environmentSchema,
        version: z.number().int().positive(),
        status: z.enum(['draft', 'archived']),
        definition: productInputSchema.omit({ env: true }),
      }),
      { env },
    ),
  )
export function productQuery(table: string) {
  return `SELECT * FROM ${table
    .split('.')
    .map((part) => `"${part.replaceAll('"', '""')}"`)
    .join('.')} LIMIT 100`
}
