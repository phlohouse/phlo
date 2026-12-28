/** A report, as the API answers it to its author. */
import { startSettings } from '@/lib/reports'
import type { Report, ReportSummary } from '@/lib/data/api/reports'

type Changes = Partial<Omit<Report, 'summary'>> & {
  summary?: Partial<ReportSummary>
}

export const report = ({ summary, ...rest }: Changes = {}): Report => ({
  env: 'prod',
  asset: 'report_sales',
  waiting_for_build: false,
  warnings: [],
  parameters: {},
  builds: [
    {
      id: 'b-1',
      run_id: 'run-1',
      built_at: '2026-06-14T09:00:00Z',
      built_as: 'ada@shop.test',
      current: true,
      pdf: false,
    },
  ],
  text: '```report\ntitle: Sales\n```\n',
  digest: 'd-1',
  settings: startSettings,
  saved_by: 'ada@shop.test',
  changed_elsewhere: false,
  ...rest,
  summary: {
    name: 'sales',
    title: 'Sales',
    author: 'ada@shop.test',
    built_at: '2026-06-14T09:00:00Z',
    tables: ['marts.sales'],
    can_edit: true,
    can_manage: true,
    problem: null,
    ...summary,
  },
})
