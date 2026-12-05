/** Which query engine SQL cells run on, shared with every cell without prop drilling. */
import * as React from 'react'

/** Display name of the lakehouse query engine SQL cells run on (for example "Trino"). */
export const QueryEngineLabel = React.createContext<string | null>(null)

export function useEngineLabel() {
  return React.useContext(QueryEngineLabel)
}
