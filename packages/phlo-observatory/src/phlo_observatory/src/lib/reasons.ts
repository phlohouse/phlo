/** What a reason still stops: tables, and jobs that build none. */
import type { FailureReason } from './data/api/activity'

type Stops = Pick<FailureReason, 'stopped_count' | 'retrying_count' | 'jobs'>

export const standingJobs = ({ jobs }: Pick<Stops, 'jobs'>) =>
  jobs.filter((job) => job.state !== 'recovered')

/** How many tables and jobs it still stops. */
export const standingCount = (reason: Stops) =>
  reason.stopped_count + standingJobs(reason).length

export const isStanding = (reason: Stops) => standingCount(reason) > 0

/** Whether everything it still stops has been started again. */
export const isRetrying = (reason: Stops) =>
  isStanding(reason) &&
  reason.retrying_count === reason.stopped_count &&
  standingJobs(reason).every((job) => job.state === 'retrying')
