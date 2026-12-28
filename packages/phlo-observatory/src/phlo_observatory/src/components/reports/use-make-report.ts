/** Begins a report about the rows of a query, for someone who may write one. */
import { getRouteApi, useNavigate } from '@tanstack/react-router'
import { useActionPermission } from '@/components/phlo/action-availability'
import type { Env } from '@/lib/data/types'

const appRoute = getRouteApi('/_app')

/** Undefined where reports are turned off, and for someone who may not write one. */
export function useMakeReport(env: Env) {
  const navigate = useNavigate()
  const { workspaceFeatures } = appRoute.useLoaderData()
  const may = useActionPermission('v1_report_save').allowed
  if (!may || workspaceFeatures?.reports === false) return undefined
  return (query: { title: string; sql: string }) =>
    void navigate({ to: '/reports/new', search: { env, ...query } })
}
