/** What people call a job, wherever a page only knows its id. */
import * as React from 'react'
import { getJobNames } from '@/lib/data/api/pipelines'
import { readAgain, useRead } from '@/lib/use-read'
import { formatJobLabel } from '@/lib/utils'
import type { Env } from '@/lib/data/types'

export type NameOfJob = (id: string) => string

const names = React.createContext<NameOfJob>(formatJobLabel)
const key = 'job-names'
const often = 60_000

/** Reads the names once for all pages. Until then a job goes by what its id says. */
export function JobNamesProvider({
  env,
  children,
}: {
  env: Env
  children: React.ReactNode
}) {
  const { value } = useRead(
    [key, env],
    () => getJobNames({ data: env }),
    true,
    { every: often, withPage: false },
  )
  const nameOf = React.useCallback<NameOfJob>(
    (id) => value?.[id] ?? formatJobLabel(id),
    [value],
  )
  return <names.Provider value={nameOf}>{children}</names.Provider>
}

/** Someone gave a job another name. */
export const readJobNamesAgain = () => readAgain(key)

export const useJobName = () => React.useContext(names)

export const JobName = ({ id }: { id: string }) => <>{useJobName()(id)}</>

/** A name of several words stands in quotation marks inside a sentence. */
export const quotedName = (name: string) =>
  name.includes(' ') ? `“${name}”` : name
