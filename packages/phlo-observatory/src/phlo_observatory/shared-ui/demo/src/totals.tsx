/** What was harvested in each month of the last year. */
import {
  ColumnBars,
  DataTable,
  PageBody,
  PageHeader,
  Panel,
} from '@phlohouse/ui'
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
} from '@phlohouse/ui/chart'
import { Bar, BarChart, CartesianGrid, XAxis } from 'recharts'
import { renderLink } from './links'
import { useHarvests, useSettings, weight } from './data'
import type { Column } from '@phlohouse/ui'

type Month = { month: string; kilos: number; times: number }

export default function Totals() {
  const { units } = useSettings()
  const byMonth = new Map<string, Month>()
  for (const { day, kilos } of useHarvests()) {
    const month = day.slice(0, 7)
    const total = byMonth.get(month) ?? { month, kilos: 0, times: 0 }
    total.kilos += kilos
    total.times += 1
    byMonth.set(month, total)
  }
  const months = [...byMonth.values()]
    .toSorted((a, b) => a.month.localeCompare(b.month))
    .slice(-12)
  const columns: Array<Column<Month>> = [
    { key: 'month', head: 'Month', cell: ({ month }) => month, heads: true },
    { key: 'times', head: 'Times', cell: ({ times }) => times, kind: 'number' },
    {
      key: 'weight',
      head: 'Weight',
      cell: ({ kilos }) => weight(kilos, units),
      kind: 'number',
    },
  ]
  return (
    <>
      <PageHeader
        title="Totals"
        crumbs={[{ label: 'Every harvest', to: '/harvest' }]}
        renderLink={renderLink}
      />
      <PageBody>
        <Panel className="p-4">
          <ChartContainer
            label="Kilos harvested by month"
            config={{ kilos: { label: 'Kilos', color: 'var(--primary)' } }}
            className="h-64 w-full"
          >
            <BarChart data={months}>
              <CartesianGrid vertical={false} />
              <XAxis dataKey="month" tickLine={false} axisLine={false} />
              <ChartTooltip content={<ChartTooltipContent />} />
              <Bar dataKey="kilos" fill="var(--color-kilos)" radius={3} />
            </BarChart>
          </ChartContainer>
        </Panel>
        <DataTable
          label="Harvest by month"
          columns={columns}
          rows={months.toReversed()}
          rowKey={({ month }) => month}
        />
        <Panel className="p-4">
          <ColumnBars
            label="Times by month, without a chart library"
            bars={months.map(({ month, times }) => ({
              value: times,
              says: `${month}: ${times} times`,
            }))}
            className="h-24"
          />
        </Panel>
      </PageBody>
    </>
  )
}
