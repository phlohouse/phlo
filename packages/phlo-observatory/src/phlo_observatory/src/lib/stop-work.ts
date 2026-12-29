/** Stops what someone started: a run, a load of many days, or what the computer does. */
import { cancelBackfill, getRunPage } from '@/lib/data/api/activity'
import { stopHostJob } from '@/lib/data/api/host'
import { cancelRun, cancellableStatus } from '@/lib/data/api/pipelines'
import { counted } from './words'
import type { WorkItem } from '@/lib/data/api/work'
import type { Env } from '@/lib/data/types'

type Cancellable = NonNullable<ReturnType<typeof cancellableStatus>>

export const stopRun = (env: Env, id: string, status: Cancellable) =>
  cancelRun({
    data: {
      env,
      run_id: id,
      expected_status: status,
      idempotency_key: crypto.randomUUID(),
      confirmed: true,
    },
  })

/** Hundreds of runs can take more than one request. */
export async function stopLoad(env: Env, id: string) {
  const key = crypto.randomUUID()
  for (let left = Infinity; left > 0;) {
    const answer = await cancelBackfill({
      data: { env, backfill_id: id, idempotency_key: key, confirmed: true },
    })
    if (answer.problem) throw new Error(answer.problem)
    if (!answer.stopped && answer.left >= left)
      throw new Error(
        `${counted(answer.left, 'run')} could not be stopped yet. Try again.`,
      )
    left = answer.left
  }
}

export async function stopWork(
  env: Env,
  { what, id }: Pick<WorkItem, 'what' | 'id'>,
) {
  if (what === 'host_job') return stopHostJob({ data: { env, id } })
  if (what === 'backfill') return stopLoad(env, id)
  const { story } = await getRunPage({ data: { env, id } })
  const status = cancellableStatus(story.status)
  // It ended while someone read the question.
  return status ? stopRun(env, id, status) : undefined
}
