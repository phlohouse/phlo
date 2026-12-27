/** What runs a command that a page shows, or null when these pages cannot run it for this person. */
import * as React from 'react'
import type { KnownCommand } from './commands'

type Runner = (
  command: string,
  /** What runs it, for a command that is not one of those these pages know by heart. */
  as?: KnownCommand,
) => (() => void | Promise<void>) | null

export const RunsContext = React.createContext<Runner>(() => null)

export const useRunner = () => React.useContext(RunsContext)
