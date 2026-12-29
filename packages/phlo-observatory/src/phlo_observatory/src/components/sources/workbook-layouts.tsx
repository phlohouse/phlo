/** The layouts of Excel workbooks that the project knows. */
import { Link } from '@tanstack/react-router'
import { PageBody } from '@/components/phlo/page'
import { EmptyState, PanelUnavailable } from '@/components/phlo/states'
import { ListPad, Pane } from '@/components/ui/split'
import { DataTable, rowLinkClass } from '@/components/ui/table'
import { counted } from '@/lib/words'
import type { Column } from '@/components/ui/table'
import type { WorkbookLayoutName } from '@/lib/data/api/workbooks'
import type { Env } from '@/lib/data/types'

type Read =
  | { state: 'available'; data: { items: Array<WorkbookLayoutName> } }
  | { state: 'unavailable'; error: string }

const columns = (env: Env): Array<Column<WorkbookLayoutName>> => [
  {
    key: 'name',
    head: 'Layout',
    heads: true,
    width: '30%',
    cell: ({ name }) => (
      <Link
        to="/workbooks/$name"
        params={{ name }}
        search={{ env }}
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

export function WorkbookLayouts({ env, read }: { env: Env; read: Read }) {
  if (read.state === 'unavailable')
    return (
      <ListPad>
        <PanelUnavailable title="Excel workbooks" message={read.error} />
      </ListPad>
    )
  const { items } = read.data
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
