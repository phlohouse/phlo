/** Begins a report about the rows of a query, for someone who may write one. */
import { useNavigate } from '@tanstack/react-router'
import { useActionPermission } from '@/components/phlo/action-availability'
import { useCapabilityPage } from '@/lib/capability-pages'
import type { Env } from '@/lib/data/types'

/** Undefined where nothing draws reports, and for someone who may not write one. */
export function useMakeReport(env: Env) {
  const navigate = useNavigate()
  const hasReports = Boolean(useCapabilityPage('reports'))
  const may = useActionPermission('v1_report_save').allowed
  if (!may || !hasReports) return undefined
  return (query: { title: string; sql: string }) =>
    void navigate({ to: '/reports/new', search: { env, ...query } })
}
