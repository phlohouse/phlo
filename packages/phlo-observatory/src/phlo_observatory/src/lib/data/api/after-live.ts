/** What is left to do once new tables are there: files that still go out, words and checks. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { readAsset, readChecks } from './assets'
import { environmentSchema, optionalRead } from './client'
import { readTableAbout, readTableMap } from './tables'

const mostFiles = 5

async function readFiles(env: string, models: Array<string>) {
  const maps = await Promise.all(
    models.map((table) => optionalRead(readTableMap({ env, table }))),
  )
  const files = maps.flatMap((map) =>
    map.state === 'available'
      ? [...map.data.direct.tables, ...map.data.further.tables].flatMap(
          (table) => (table.kind === 'file' ? table.asset_id : []),
        )
      : [],
  )
  return Promise.all(
    [...new Set(files)].slice(0, mostFiles).map(async (id) => {
      const about = await optionalRead(readTableAbout(env, id))
      return {
        id,
        next_at: about.state === 'available' ? about.data.next_at : null,
      }
    }),
  )
}

async function readNew(env: string, model: string) {
  const read = await optionalRead(
    Promise.all([readAsset(env, model), readChecks(env, model)]),
  )
  if (read.state !== 'available') return []
  const [asset, checks] = read.data
  return [
    {
      model,
      relation: asset.relation,
      columns: asset.columns,
      checks: checks.definitions.length,
    },
  ]
}

const models = z.array(z.string().min(1).max(512)).max(20)

/** The exported files made from these models, however far on. */
export const getFilesFrom = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, models }))
  .handler(({ data }) => readFiles(data.env, data.models))
export type FileFrom = Awaited<ReturnType<typeof getFilesFrom>>[number]

/** What is known of tables that are there since a change went live. */
export const getNewTables = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, models }))
  .handler(async ({ data }) =>
    (
      await Promise.all(data.models.map((model) => readNew(data.env, model)))
    ).flat(),
  )
export type NewTable = Awaited<ReturnType<typeof getNewTables>>[number]
