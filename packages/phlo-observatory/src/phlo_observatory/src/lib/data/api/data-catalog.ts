/**
 * Typed server functions for querying and editing phlo-catalog via phlo-api.
 */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'

export const catalogStatusSchema = z.object({
  enabled: z.boolean(),
  status: z.string(),
})

export const catalogOwnerSchema = z.object({
  asset_id: z.string(),
  principal: z.string(),
  principal_type: z.enum(['user', 'group']),
  role: z.enum(['owner', 'steward', 'expert']),
  created_at: z.string(),
})

export const catalogFacetBucketSchema = z.object({
  value: z.string(),
  count: z.number().int().nonnegative(),
})

export const catalogFacetsSchema = z.object({
  kind: z.array(catalogFacetBucketSchema).default([]),
  namespace: z.array(catalogFacetBucketSchema).default([]),
  engine: z.array(catalogFacetBucketSchema).default([]),
  owner: z.array(catalogFacetBucketSchema).default([]),
  tag: z.array(catalogFacetBucketSchema).default([]),
  term: z.array(catalogFacetBucketSchema).default([]),
  classification: z.array(catalogFacetBucketSchema).default([]),
  quality_status: z.array(catalogFacetBucketSchema).default([]),
  freshness: z.array(catalogFacetBucketSchema).default([]),
})

export const catalogAssetSummarySchema = z.object({
  id: z.string(),
  urn: z.string(),
  kind: z.string(),
  name: z.string(),
  namespace: z.string(),
  engine: z.string(),
  store: z.string(),
  description: z.string().nullable(),
  human_description: z.string().nullable(),
  technical_description: z.string().nullable(),
  description_source: z.enum(['human', 'technical', 'none']),
  schema_version: z.string().nullable(),
  owners: z.array(catalogOwnerSchema),
  tags: z.array(z.string()),
  terms: z.array(z.string()),
  quality_status: z.string().nullable(),
  freshness_status: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
})

export const catalogSearchResponseSchema = z.object({
  items: z.array(catalogAssetSummarySchema),
  total: z.number().int().nonnegative(),
  facets: catalogFacetsSchema,
})

export const catalogColumnSchema = z.object({
  name: z.string(),
  data_type: z.string(),
  nullable: z.boolean(),
  ordinal_position: z.number().int(),
  description: z.string().nullable(),
  human_description: z.string().nullable(),
  technical_description: z.string().nullable(),
  description_source: z.enum(['human', 'technical', 'none']),
  tags: z.array(z.string()),
  classification: z.string().nullable(),
  masked_by: z.string().nullable(),
})

export const catalogTagSchema = z.object({
  id: z.string(),
  name: z.string(),
  category: z.string(),
  description: z.string().nullable(),
})

export const catalogTermSchema = z.object({
  id: z.string(),
  name: z.string(),
  definition: z.string(),
  synonyms: z.array(z.string()),
  parent_id: z.string().nullable(),
})

export const catalogSignalSchema = z.object({
  asset_id: z.string(),
  kind: z.string(),
  status: z.string(),
  payload: z.json(),
  recorded_at: z.string(),
})

export const catalogAssetDetailSchema = z.object({
  id: z.string(),
  urn: z.string(),
  kind: z.string(),
  name: z.string(),
  namespace: z.string(),
  engine: z.string(),
  store: z.string(),
  description: z.string().nullable(),
  human_description: z.string().nullable(),
  technical_description: z.string().nullable(),
  description_source: z.enum(['human', 'technical', 'none']),
  docs: z.string().nullable(),
  links: z.array(z.object({ label: z.string(), url: z.string() })),
  schema_version: z.string().nullable(),
  columns: z.array(catalogColumnSchema),
  owners: z.array(catalogOwnerSchema),
  tags: z.array(catalogTagSchema),
  terms: z.array(catalogTermSchema),
  signals: z.array(catalogSignalSchema),
  created_at: z.string(),
  updated_at: z.string(),
})

export const catalogLineageGraphSchema = z.object({
  root_id: z.string(),
  nodes: z.array(
    z.object({
      id: z.string(),
      urn: z.string(),
      kind: z.string(),
      name: z.string(),
      namespace: z.string(),
      depth: z.number().int(),
    }),
  ),
  edges: z.array(
    z.object({
      upstream_id: z.string(),
      upstream_urn: z.string(),
      downstream_id: z.string(),
      downstream_urn: z.string(),
      source: z.string(),
      column_map: z
        .record(z.string(), z.array(z.string()))
        .nullable()
        .optional(),
      run_id: z.string().nullable().optional(),
      recorded_at: z.string(),
    }),
  ),
})

export const catalogChangeSchema = z.object({
  id: z.string(),
  asset_id: z.string().nullable(),
  entity_type: z.string(),
  entity_key: z.string(),
  action: z.string(),
  who: z.string(),
  created_at: z.string(),
})

export type CatalogTermTreeNode = {
  term: z.infer<typeof catalogTermSchema>
  asset_count: number
  children: Array<CatalogTermTreeNode>
}

const catalogTermTreeNodeSchema: z.ZodType<CatalogTermTreeNode> = z.lazy(() =>
  z.object({
    term: catalogTermSchema,
    asset_count: z.number().int().nonnegative(),
    children: z.array(catalogTermTreeNodeSchema),
  }),
)

export type CatalogAssetSummary = z.infer<typeof catalogAssetSummarySchema>
export type CatalogAssetDetail = z.infer<typeof catalogAssetDetailSchema>
export type CatalogSearchResponse = z.infer<typeof catalogSearchResponseSchema>
export type CatalogLineageGraph = z.infer<typeof catalogLineageGraphSchema>
export type CatalogChange = z.infer<typeof catalogChangeSchema>

export const getCatalogStatus = createServerFn({ method: 'GET' }).handler(() =>
  phloApi('/api/v1/catalog/status', catalogStatusSchema),
)

export const searchCatalogAssets = createServerFn({ method: 'GET' })
  .inputValidator(
    z.object({
      q: z.string().optional(),
      facets: z.string().optional(),
      limit: z.number().int().min(1).max(200).optional(),
    }),
  )
  .handler(({ data }) => {
    const params = new URLSearchParams()
    if (data.q?.trim()) params.set('q', data.q.trim())
    if (data.facets?.trim()) params.set('facets', data.facets.trim())
    if (data.limit) params.set('limit', String(data.limit))
    const query = params.toString()
    return phloApi(
      `/api/v1/catalog/assets${query ? `?${query}` : ''}`,
      catalogSearchResponseSchema,
    )
  })

export const getCatalogAssetDetail = createServerFn({ method: 'GET' })
  .inputValidator(z.object({ id: z.string().min(1) }))
  .handler(({ data }) =>
    phloApi(
      `/api/v1/catalog/assets/${encodeURIComponent(data.id)}`,
      catalogAssetDetailSchema,
    ),
  )

export const getCatalogLineage = createServerFn({ method: 'GET' })
  .inputValidator(
    z.object({
      id: z.string().min(1),
      columns: z.boolean().default(true),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `/api/v1/catalog/assets/${encodeURIComponent(data.id)}/lineage?direction=both&depth=3&columns=${data.columns ? 'true' : 'false'}`,
      catalogLineageGraphSchema,
    ),
  )

export const getCatalogChanges = createServerFn({ method: 'GET' })
  .inputValidator(z.object({ assetId: z.string().min(1) }))
  .handler(({ data }) =>
    phloApi(
      `/api/v1/catalog/changes?asset_id=${encodeURIComponent(data.assetId)}&limit=50`,
      z.array(catalogChangeSchema),
    ),
  )

export const getCatalogTermTree = createServerFn({ method: 'GET' }).handler(
  () =>
    phloApi('/api/v1/catalog/terms/tree', z.array(catalogTermTreeNodeSchema)),
)

export const patchCatalogAsset = createServerFn({ method: 'POST' })
  .inputValidator(
    z.object({
      id: z.string().min(1),
      description: z.string().optional(),
      tag_names: z.array(z.string()).optional(),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `/api/v1/catalog/assets/${encodeURIComponent(data.id)}`,
      catalogAssetDetailSchema,
      {
        method: 'PATCH',
        body: JSON.stringify({
          description: data.description,
          tag_names: data.tag_names,
        }),
      },
    ),
  )
