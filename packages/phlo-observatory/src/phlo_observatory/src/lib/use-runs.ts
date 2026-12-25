/** What runs a command that a page shows, or null when these pages cannot run it for this person. */
import * as React from 'react'

type Runner = (command: string) => (() => void | Promise<void>) | null

export const RunsContext = React.createContext<Runner>(() => null)

export const useRunner = () => React.useContext(RunsContext)
