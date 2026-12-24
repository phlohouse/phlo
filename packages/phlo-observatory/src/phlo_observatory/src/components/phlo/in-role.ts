/** The role that a part of the page reads tables in, where that is not Observatory's own. */
import * as React from 'react'
import type { NotebookRole } from '@/lib/data/api/role'

export const InRole = React.createContext<NotebookRole>(undefined)
export const useInRole = () => React.useContext(InRole)
