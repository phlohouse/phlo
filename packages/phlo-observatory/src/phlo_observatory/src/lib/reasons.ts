/** What a reason still stops: tables, and jobs that build none. */
import type { FailureReason } from './data/api/activity'

type Stops = Pick<FailureReason, 'stopped_count' | 'retrying_count' | 'jobs'>

export const standingJobs = ({ jobs }: Pick<Stops, 'jobs'>) =>
  jobs.filter((job) => job.state !== 'recovered')

/** How many tables and jobs it still stops. */
export const standingCount = (reason: Stops) =>
  reason.stopped_count + standingJobs(reason).length

export const isStanding = (reason: Stops) => standingCount(reason) > 0

/** Why a reason stops nothing any more. */
export const overWords = ({
  gone_count: gone,
  recovered_count: recovered,
  jobs,
}: Pick<FailureReason, 'gone_count' | 'recovered_count' | 'jobs'>) =>
  !gone
    ? 'Everything it stopped has worked since.'
    : recovered || jobs.length
      ? 'What it stopped has worked since, or is no longer in the project.'
      : 'What it stopped is no longer in the project.'

/** Whether everything it still stops has been started again. */
export const isRetrying = (reason: Stops) =>
  isStanding(reason) &&
  reason.retrying_count === reason.stopped_count &&
  standingJobs(reason).every((job) => job.state === 'retrying')
