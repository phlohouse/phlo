/** Merges conditional Tailwind class names without conflicts. */
import { clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'
import type { ClassValue } from 'clsx'

export function cn(...inputs: Array<ClassValue>) {
  return twMerge(clsx(inputs))
}

/** Human-readable display label for Dagster's implicit `__ASSET_JOB` jobs. */
export function formatJobLabel(jobId: string): string {
  if (jobId === '__ASSET_JOB' || jobId.startsWith('__ASSET_JOB_')) {
    return 'Ad-hoc materialization'
  }
  return jobId
}
