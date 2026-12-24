/** Presents query results as a data grid or execution plan. */
import { isNumber, typeWords } from '@/lib/table-facts'
import { number } from '@/lib/words'
import { DataTable, RowButton, rowNumber } from '@/components/ui/table'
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

export function ResultsGrid({
  result,
  picked = null,
  onPick,
}: {
  result: QueryResult
  /** The row that a panel beside the answer is about. */
  picked?: number | null
  /** Leave it out where nothing stands beside the answer. */
  onPick?: (at: number) => void
}) {
  const at = new Map(result.rows.map((row, index) => [row, index]))
  return (
    <DataTable
      label="Query results"
      check="query-results"
      fills
      rows={result.rows}
      isSelected={(row) => at.get(row) === picked}
      columns={[
        onPick
          ? {
              ...rowNumber(),
              cell: (_, index) => (
                <RowButton
                  aria-label={`Look at row ${number(index + 1)}`}
                  aria-current={index === picked ? 'true' : undefined}
                  onClick={() => onPick(index)}
                  className="text-faint"
                >
                  {index + 1}
                </RowButton>
              ),
            }
          : rowNumber(),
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
