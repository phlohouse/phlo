/** Merges conditional Tailwind class names without conflicts. */
import { clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'
import { describeCron } from './notebook'
import type { ClassValue } from 'clsx'

export function cn(...inputs: Array<ClassValue>) {
  return twMerge(clsx(inputs))
}

// A job that only a schedule made is named after it: schedule_0_6_*_*_*
const scheduled = /^schedule_((?:[^_]+_){4}[^_]+)$/

/** What people call a job whose name phlo or its orchestrator made up. */
export function formatJobLabel(jobId: string): string {
  if (jobId === '__ASSET_JOB' || jobId.startsWith('__ASSET_JOB_')) {
    return 'Ad-hoc materialization'
  }
  const cron = scheduled.exec(jobId)?.[1]
  return cron
    ? describeCron(cron.replaceAll('_', ' ').replaceAll('~', '/'))
    : jobId
}
