/** Renders an expandable query catalog for opening table preview queries. */
import * as React from 'react'
import { ChevronDownIcon, ChevronRightIcon } from 'lucide-react'
import { queryTableName } from '@/lib/query-workspace'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { SearchInput } from '@/components/ui/input'
import type { SavedQuery } from '@/lib/data/api/query'
import type { QueryTable } from '@/lib/query-workspace'

type Catalog = {
  name: string
  truncated: boolean
  schemas: Array<{ name: string; tables: Array<string> }>
}

export function CatalogTree({
  catalog,
  saved,
  selected,
  onSelect,
  onOpenSaved,
  activeSaved,
  className,
}: {
  catalog: Array<Catalog>
  saved: Array<SavedQuery>
  selected: string
  onSelect: (table: QueryTable) => void
  onOpenSaved: (id: string) => void
  activeSaved?: string
  className?: string
}) {
  const [open, setOpen] = React.useState(
    () =>
      new Set(
        catalog.flatMap((c) =>
          c.schemas.slice(0, 1).map((s) => `${c.name}.${s.name}`),
        ),
      ),
  )
  const [q, setQ] = React.useState('')
  const needle = q.trim().toLowerCase()
  const toggle = (key: string) =>
    setOpen((old) => {
      const next = new Set(old)
      next.has(key) ? next.delete(key) : next.add(key)
      return next
    })
  return (
    <div className={cn('flex min-h-0 flex-col gap-0.5', className)}>
      <SearchInput
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Find a table"
        aria-label="Find a table"
        className="mb-2"
      />
      <ul
        role="tree"
        aria-label="Catalog"
        className="m-0 flex list-none flex-col gap-0.5 p-0"
      >
        {catalog.flatMap((c) =>
          c.schemas.map((schema) => {
            const key = `${c.name}.${schema.name}`
            const tables = schema.tables.filter((table) =>
              table.toLowerCase().includes(needle),
            )
            if (
              needle &&
              !schema.name.toLowerCase().includes(needle) &&
              !tables.length
            )
              return null
            const expanded = needle.length > 0 || open.has(key)
            return (
              <li
                key={key}
                role="treeitem"
                aria-expanded={expanded}
                aria-selected={false}
              >
                <Button
                  variant="item"
                  onClick={() => toggle(key)}
                  className="min-h-7 gap-1.5 px-2 py-0"
                >
                  {expanded ? (
                    <ChevronDownIcon className="size-3" />
                  ) : (
                    <ChevronRightIcon className="size-3" />
                  )}
                  <span className="truncate font-medium text-foreground">
                    {schema.name}
                  </span>
                  <span className="ml-auto text-[11.5px] text-muted-foreground">
                    {schema.tables.length}
                  </span>
                </Button>
                {expanded ? (
                  <ul role="group" className="m-0 list-none p-0">
                    {tables.map((table) => {
                      const tableRef = {
                        catalog: c.name,
                        schema: schema.name,
                        table,
                      }
                      const fq = queryTableName(tableRef)
                      return (
                        <li
                          key={fq}
                          role="treeitem"
                          aria-selected={selected === fq}
                        >
                          <Button
                            variant="item"
                            aria-pressed={selected === fq}
                            className="min-h-7 py-0 pl-7 font-mono text-[12.5px]"
                            onClick={() => onSelect(tableRef)}
                          >
                            {table}
                          </Button>
                        </li>
                      )
                    })}
                  </ul>
                ) : null}
              </li>
            )
          }),
        )}
      </ul>
      <div
        className="px-2 pt-[18px] pb-1.5 text-xs text-muted-foreground"
        id="saved-queries"
      >
        Saved queries
      </div>
      <ul aria-labelledby="saved-queries" className="m-0 list-none p-0">
        {saved.map((item) => (
          <li key={item.id}>
            <Button
              variant="item"
              aria-pressed={activeSaved === item.id}
              className="min-h-7 px-2 py-0"
              onClick={() => onOpenSaved(item.id)}
            >
              <span className="truncate">{item.name}</span>
            </Button>
          </li>
        ))}
      </ul>
    </div>
  )
}
