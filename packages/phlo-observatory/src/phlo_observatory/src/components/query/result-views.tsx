/** Presents query results as a data grid or execution plan. */
import { isNumber, typeWords } from '@/lib/table-facts'
import { DataTable, rowNumber } from '@/components/ui/table'
import type { Column } from '@/components/ui/table'
import type { QueryResult } from '@/lib/data/api/query'

export { numericResultColumns as numericColumns } from '@/lib/query-results'
export { ResultsChart, ResultsPivot } from './result-builder'

const display = (value: unknown) =>
  value === null
    ? 'NULL'
    : typeof value === 'object'
      ? JSON.stringify(value)
      : String(value)

export function ResultsGrid({ result }: { result: QueryResult }) {
  return (
    <DataTable
      label="Query results"
      fills
      rows={result.rows}
      columns={[
        rowNumber(),
        ...result.columns.map(
          (column): Column<QueryResult['rows'][number]> => ({
            key: column.name,
            head: column.name,
            hint: `${typeWords(column.type)} (${column.type ?? 'type not known'})`,
            kind: isNumber(column.type) ? 'number' : 'text',
            title: (row) => display(row[column.name]),
            cell: (row) =>
              row[column.name] === null ? (
                <span className="text-faint">empty</span>
              ) : (
                display(row[column.name])
              ),
          }),
        ),
      ]}
    />
  )
}

export function PlanView({ result }: { result: QueryResult }) {
  return (
    <div
      role="region"
      aria-label="Query plan"
      tabIndex={0}
      className="min-h-0 flex-1 overflow-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
    >
      <pre className="m-0 px-4 py-4 font-mono text-[12.5px] leading-6 whitespace-pre-wrap text-text-2">
        {result.rows
          .map((row) =>
            result.columns
              .map((column) => display(row[column.name]))
              .join('\n'),
          )
          .join('\n')}
      </pre>
    </div>
  )
}
