/** Which query engines SQL cells can run on, shared with every cell without prop drilling. */
import * as React from 'react'
import type { QueryEngineInfo } from '@/lib/data/api/notebooks'
import type { NotebookCell } from '@/lib/notebook'

/** The selected engine (what a cell that picks none runs on) and every installed one. */
export type QueryEngines = {
  selected: QueryEngineInfo
  engines: ReadonlyArray<QueryEngineInfo>
}

export const QueryEngineContext = React.createContext<QueryEngines | null>(null)

export function useQueryEngines() {
  return React.useContext(QueryEngineContext)
}

/** Display name of the engine a lakehouse SQL cell runs on (for example "Trino"). */
export function engineLabelFor(
  engines: QueryEngines | null,
  cell: Pick<NotebookCell, 'query_engine'>,
): string | null {
  const name = cell.query_engine
  if (!name) return engines?.selected.label ?? null
  return engines?.engines.find((item) => item.name === name)?.label ?? name
}

/** Display name of the engine `cell` runs on, from the page's engines. */
export function useEngineLabel(cell: Pick<NotebookCell, 'query_engine'>) {
  return engineLabelFor(useQueryEngines(), cell)
}

/** Whether `cell` runs on the selected engine, the one pipeline models run on. */
export function onSelectedEngine(
  engines: QueryEngines | null,
  cell: Pick<NotebookCell, 'query_engine'>,
) {
  return !cell.query_engine || cell.query_engine === engines?.selected.name
}
