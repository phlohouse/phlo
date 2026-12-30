/** The layouts of Excel workbooks that the project knows: the Excel tab of Sources. */
import {
  DataTable,
  EmptyState,
  ListPad,
  PageBody,
  PageSkeleton,
  Pane,
  PanelUnavailable,
  counted,
  leadsTo,
  rowLinkClass,
  useRead,
} from '@phlo/observatory'
import { Link } from '@tanstack/react-router'
import { getWorkbookLayouts } from './api'
import type { Column } from '@phlo/observatory'
import type { WorkbookLayoutName } from './api'

const columns = (env: string): Array<Column<WorkbookLayoutName>> => [
  {
    key: 'name',
    head: 'Layout',
    heads: true,
    width: '30%',
    cell: ({ name }) => (
      <Link
        {...leadsTo(`/workbooks/${name}`, { env })}
        className={rowLinkClass}
      >
        {name}
      </Link>
    ),
  },
  {
    key: 'state',
    head: 'Workbooks',
    width: '22%',
    title: ({ problem }) => problem ?? undefined,
    cell: ({ problem, loaded, workbook_count: workbooks }) =>
      problem ? (
        <span className="text-bad-text">Its file has a mistake</span>
      ) : loaded ? (
        counted(workbooks, 'workbook')
      ) : (
        <span className="text-muted-foreground">Not loaded from here</span>
      ),
  },
  {
    key: 'about',
    head: 'About',
    phone: 'line',
    title: ({ description }) => description,
    cell: ({ description }) => description,
  },
]

export function WorkbookLayouts({ env }: { env: string }) {
  const { value, error } = useRead(['workbooks', env], () =>
    getWorkbookLayouts(env),
  )
  if (error)
    return (
      <ListPad>
        <PanelUnavailable title="Excel workbooks" message={error} />
      </ListPad>
    )
  if (!value) return <PageSkeleton />
  const { items } = value
  if (!items.length)
    return (
      <PageBody>
        <EmptyState title="phlo knows no Excel layout yet">
          Show it where the values are in one workbook. It then loads every
          workbook with the same layout.
        </EmptyState>
      </PageBody>
    )
  return (
    <Pane>
      <DataTable
        label="Layouts of Excel workbooks"
        fills
        stacks
        columns={columns(env)}
        rows={items}
        rowKey={({ name }) => name}
      />
    </Pane>
  )
}
