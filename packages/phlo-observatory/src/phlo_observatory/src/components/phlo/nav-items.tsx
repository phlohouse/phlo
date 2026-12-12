/** Defines the primary Observatory navigation destinations and icons. */
import {
  BarChart3Icon,
  BoxIcon,
  DatabaseIcon,
  DownloadIcon,
  GitBranchIcon,
  LayoutGridIcon,
  NotebookIcon,
  PlugIcon,
  SlidersHorizontalIcon,
  SparklesIcon,
  SquareTerminalIcon,
  TriangleAlertIcon,
  WorkflowIcon,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

export type NavSection = 'observe' | 'data' | 'build' | 'footer'

type NavItem = {
  to:
    | '/'
    | '/incidents'
    | '/assets'
    | '/sources'
    | '/data-products'
    | '/metrics'
    | '/connect'
    | '/query'
    | '/notebooks'
    | '/pipelines'
    | '/transform'
    | '/branches'
    | '/settings'
  label: string
  Icon: LucideIcon
  exact: boolean
  section: NavSection
  /** Shown in the phone tab bar */
  mobile: boolean
}

export const navItems: Array<NavItem> = [
  {
    to: '/',
    label: 'Overview',
    Icon: LayoutGridIcon,
    exact: true,
    section: 'observe',
    mobile: true,
  },
  {
    to: '/incidents',
    label: 'Incidents',
    Icon: TriangleAlertIcon,
    exact: false,
    section: 'observe',
    mobile: true,
  },
  {
    to: '/pipelines',
    label: 'Pipelines',
    Icon: WorkflowIcon,
    exact: false,
    section: 'observe',
    mobile: true,
  },
  {
    to: '/assets',
    label: 'Assets',
    Icon: DatabaseIcon,
    exact: false,
    section: 'data',
    mobile: true,
  },
  {
    to: '/sources',
    label: 'Sources',
    Icon: DownloadIcon,
    exact: false,
    section: 'data',
    mobile: false,
  },
  {
    to: '/data-products',
    label: 'Data products',
    Icon: BoxIcon,
    exact: false,
    section: 'data',
    mobile: false,
  },
  {
    to: '/metrics',
    label: 'Metrics',
    Icon: BarChart3Icon,
    exact: false,
    section: 'data',
    mobile: false,
  },
  {
    to: '/connect',
    label: 'Connect',
    Icon: PlugIcon,
    exact: false,
    section: 'data',
    mobile: false,
  },
  {
    to: '/query',
    label: 'Query',
    Icon: SquareTerminalIcon,
    exact: false,
    section: 'build',
    mobile: false,
  },
  {
    to: '/notebooks',
    label: 'Notebooks',
    Icon: NotebookIcon,
    exact: false,
    section: 'build',
    mobile: false,
  },
  {
    to: '/transform',
    label: 'Transform',
    Icon: SparklesIcon,
    exact: false,
    section: 'build',
    mobile: false,
  },
  {
    to: '/branches',
    label: 'Branches',
    Icon: GitBranchIcon,
    exact: false,
    section: 'build',
    mobile: false,
  },
  {
    to: '/settings',
    label: 'Settings',
    Icon: SlidersHorizontalIcon,
    exact: false,
    section: 'footer',
    mobile: false,
  },
]
