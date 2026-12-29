/** The Models page: every model with its domain, and one model's file with what depends on it. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { readChange, readChanges } from './changes'
import { environmentSchema, optionalRead } from './client'
import { readAllTables, readTableMap } from './tables'
import { readModelSource, readTransformWorkspace } from './transform'

async function readPicked(env: string, model: string) {
  const [source, map, changes] = await Promise.all([
    optionalRead(readModelSource(env, model)),
    // A model that never ran is not on the map.
    optionalRead(readTableMap({ env, table: model, back: 1 })),
    readChanges(env, model),
  ])
  const mine = changes.items.find(
    (change) =>
      change.mine &&
      // One that only says what things are has no SQL to go on with.
      change.builds &&
      !['live', 'undone', 'thrown_away'].includes(change.state),
  )
  return {
    model,
    source,
    map: map.state === 'available' ? map.data : null,
    changes: changes.items,
    review_required: changes.review_required,
    change: mine ? await readChange(env, mine.id) : null,
  }
}

export const getModelsPage = createServerFn({ method: 'GET' })
  .validator(
    z.object({
      env: environmentSchema,
      model: z.string().min(1).max(512).optional(),
    }),
  )
  .handler(async ({ data: { env, model } }) => {
    const [workspace, tables, changes] = await Promise.all([
      readTransformWorkspace(env),
      readAllTables(env),
      readChanges(env),
    ])
    const found = workspace.models.find((item) => item.asset_id === model)
    return {
      env,
      engine: workspace.engine,
      trouble: workspace.status === 'available' ? null : workspace.reason,
      available: workspace.status === 'available',
      models: workspace.models,
      tables,
      changes: changes.items,
      picked: found ? await readPicked(env, found.asset_id) : null,
    }
  })
export type PickedModel = NonNullable<
  Awaited<ReturnType<typeof getModelsPage>>['picked']
>
